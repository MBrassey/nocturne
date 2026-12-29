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
def wav(f, n):
    open(f"{sys.argv[1]}/{f}.wav", "wb").write(b"RIFF" + struct.pack("<I", n + 36) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 22050, 44100, 2, 16) + b"data" + struct.pack("<I", n) + bytes(n))
for f in "abc":
    wav(f, n)
wav("s", 22050 * 2 * 5)
P
truncate -s 200M "$D/card.img" && mkfs.fat -F 32 "$D/card.img" >/dev/null || exit 1
./sim "$D/card.img" put "$D/a.wav" /Music/Test/a.wav "$D/b.wav" /Music/Test/b.wav "$D/c.wav" /Music/Test/c.wav >/dev/null || exit 1
for c in empty root; do truncate -s 40M "$D/$c.img" && mkfs.fat -F 32 "$D/$c.img" >/dev/null || exit 1; done
./sim "$D/root.img" put "$D/a.wav" /a.wav >/dev/null || exit 1
truncate -s 200M "$D/many.img" && mkfs.fat -F 32 "$D/many.img" >/dev/null || exit 1
f=(); for i in 1 2 3 4 5 6 7 8 9; do f+=("$D/s.wav" "/Music/Folder $i/one.wav" "$D/s.wav" "/Music/Folder $i/two.wav"); done
./sim "$D/many.img" put "${f[@]}" >/dev/null || exit 1
bad=0
C=card
t() { # name, steps
	cp --reflink=auto "$D/$C.img" "$D/run.img"
	if out=$(timeout 120 ./sim "$D/run.img" "wait:3500,$2" 2>&1) && [[ $out == *done:* ]]; then # not switched off on the way
		printf 'ok    %-28s %s\n' "$1" "$(grep -o '[0-9]* checks' <<<"$out")"
	else
		printf 'FAIL  %s\n%s\n' "$1" "$(tail -4 <<<"$out")"
		bad=1
	fi
}
s() { if grep -q "$3" <<<"$2"; then echo "ok    $1"; else printf 'FAIL  %s\n%s\n' "$1" "$(tail -3 <<<"$2")"; bad=1; fi; }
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
	t "$with: disconnect, connect" "$BT,play,$W,expect:screen=3,expect:text=WH-1000XM5,shot:$P/$with-dev.ppm,play,$W,expect:bt=2,expect:screen=2,expect:quiet,play,wait:4500,expect:bt=5"
	t "$with: device menu, back" "$BT,play,$W,back,$W,expect:screen=2,expect:bt=5,next,$W,expect:screen=3,prev,$W,expect:screen=2,expect:bt=5"
	t "$with: forget" "$BT,play,$W,down,wait:200,shot:$P/$with-forget.ppm,play,$W,expect:screen=2,expect:bt=2,expect:quiet,expect:devices=0,expect:text=Forgotten,expect:notext=Nothing found,expect:notext=Disconnected,shot:$P/$with-forgot.ppm"
	t "$with: find devices" "$BT,down,wait:200,play,wait:3000,shot:$P/$with-find.ppm,wait:15000,expect:screen=2"
	t "$with: Bluetooth off, on" "$BT,m,wait:200,expect:sel=0,play,$W,expect:bt=0,shot:$P/$with-btoff.ppm,play,wait:4500,expect:bt=5"
done
S="$SONG,m,$W,expect:screen=8"
for n in 0 1 2; do t "this song: entry $n" "$S,$(down $n)expect:sel=$n,play,$W,expect:screen=8,shot:$P/song$n.ppm,play,$W,back,wait:300,expect:screen=100,gaps:0,expect:speaker"; done
t "sleep timer says what it does" "$S,$(down 2)play,$W,expect:text=Off in 15 min,shot:$P/sleep.ppm,play,$W,expect:text=Off in 30 min,play,$W,play,$W,expect:text=Sleep timer off"
t "song at volume 0 shows the volume" "$(for i in {1..13}; do echo -n voldn,; done)wait:2000,$SONG,expect:text=0\$,shot:$P/volume0.ppm"
t "SD card row while playing" "$SONG,back,wait:200,back,wait:200,back,wait:200,$(for i in 1 2 3 4 5; do echo -n next,wait:120,; done)play,wait:300,$(down 8)play,wait:200,expect:text=Card ready,expect:speaker"
t "original system: how to return" "$(for i in 1 2 3 4 5; do echo -n next,wait:120,; done)play,wait:300,$(down 10)play,$W,expect:screen=9,expect:text=switch off and on,shot:$P/original.ppm"
t "this song: show in folder" "$S,$(down 3)play,$W,expect:screen=1,shot:$P/song3.ppm,play,$W,expect:screen=100,gaps:0,expect:speaker"
t "song: pause, next, prev, volume" "$SONG,play,$W,expect:quiet,play,$W,expect:speaker,next,$W,expect:speaker,prev,$W,expect:speaker,volup,$W,voldn,$W,shot:$P/song.ppm,expect:screen=100"
t "record, mark, pause, save, listen" "next,next,next,next,wait:200,prev,wait:200,expect:sel=3,play,$W,expect:screen=4,play,$W,m,wait:400,shot:$P/rec1.ppm,play,$W,shot:$P/rec2.ppm,play,$W,back,$W,expect:text=0:00:0,expect:text=Memo 1\$,shot:$P/rec3.ppm,play,$W,shot:$P/rec4.ppm,back,$W,back,$W,back,$W,expect:screen=0"
ON="next,play,wait:4500,expect:bt=5,back,wait:200,prev,$SONG,expect:headphones"
t "power menu on headphones" "$ON,power,$W,down,play,$W,expect:headphones,expect:bt=5,gaps:0"
t "headphones lost under power menu" "$ON,power,$W,btaway:1,wait:300,down,play,$W,expect:quiet,wait:3000,expect:quiet"
t "phones pulled under power menu" "ladder:660,$SONG,power,$W,ladder:837,wait:500,down,play,$W,expect:quiet,wait:3000,expect:quiet,play,$W,expect:speaker"
t "going over to another device" "next,play,wait:4500,expect:bt=5,down,play,wait:2500,play,wait:300,expect:text=Connecting,expect:notext=Reconnecting,shot:$P/other.ppm,wait:3500,expect:bt=5"
t "known headphones do not answer" "btaway:1,next,play,wait:9000,expect:bt=2,expect:text=Switch them on,shot:$P/btfail.ppm"
t "search finds nothing" "next,play,wait:4500,play,$W,down,play,$W,expect:devices=0,btaway:1,play,wait:2500,expect:notext=Nothing found. Use,wait:9000,expect:bt=2,expect:text=Nothing found. Use,shot:$P/btnone.ppm"
t "device menu follows a loss" "next,play,wait:4500,expect:bt=5,play,$W,btaway:1,wait:3000,expect:screen=3"
t "paused stays paused" "$SONG,play,$W,power,$W,down,play,$W,expect:quiet"
t "sleep timer ends in the recorder" "$S,$(down 2)play,$W,back,wait:300,back,wait:200,back,wait:200,back,wait:300,expect:screen=0,$(down 2)play,$W,expect:screen=4,wait:1000000,expect:screen=4,back,wait:3000,expect:screen=0"
t "Play button" "playflag:1,wait:300,expect:screen=0,playflag:200,wait:600,expect:screen=1,playflag:2500,wait:3000,expect:screen=1,playflag:1,wait:300,expect:screen=1"
t "card pulled out while playing" "$SONG,cardout,wait:4000,expect:text=Card removed,expect:notext=Can't play file,shot:$P/cardout.ppm"
# the built-in storage is there as well: whichever can be used is used, without being asked
export BUILTIN="$D/own.img" MTOOLS_SKIP_CHECK=1 # formatted as the maker does it
truncate -s 200M "$BUILTIN" && mkfs.fat -S 1024 -F 32 "$BUILTIN" >/dev/null && mmd -i "$BUILTIN" ::Music || exit 1
for i in 1 2 3 4 5 6 7 8 9; do mmd -i "$BUILTIN" "::Music/Folder $i" && mcopy -i "$BUILTIN" "$D/s.wav" "::Music/Folder $i/one.wav" && mcopy -i "$BUILTIN" "$D/s.wav" "::Music/Folder $i/two.wav" || exit 1; done
t "card pulled out: built-in" "expect:text=SD card,cardout,wait:2500,expect:text=Built-in\$,play,$W,expect:screen=1,expect:nent=9,wait:2500,expect:nent=9"
t "card pulled out in Music" "play,$W,expect:nent=1,cardout,wait:2500,expect:screen=1,expect:nent=9"
t "card pulled out while paused" "$SONG,play,$W,cardout,wait:2500,back,$W,back,$W,back,$W,expect:screen=0,play,$W,expect:nent=9"
t "card pulled out: song goes on" "$SONG,cardout,wait:9000,back,$W,back,$W,expect:screen=0,play,$W,expect:nent=9,play,$W,play,wait:1000,expect:screen=100"
t "card put in" "cardout,wait:2500,expect:text=Built-in\$,cardin,wait:2500,expect:text=SD card,play,$W,expect:nent=1"
t "card put in while playing" "cardout,wait:2500,play,$W,play,$W,play,$W,expect:screen=100,cardin,wait:4000,expect:screen=100"
t "recorder needs a card" "cardout,wait:2500,$(down 2)play,$W,expect:screen=0,expect:text=Insert a card"
cp "$D/card.img" "$D/run.img"
s "USB recovery with a song loaded" "$(timeout 100 ./sim "$D/run.img" "wait:3500,$SONG,play,$W,back,$W,back,$W,back,$W,expect:screen=0,$(tile 5)play,$W,expect:screen=6,$(down 11)expect:text=USB recovery,play,$W,expect:screen=9,down,$W,play,wait:3000" 2>&1)" "REBOOT ADFU"
# the first start after an installation restarts once, and only once
cp "$D/card.img" "$D/run.img"
s "first start: once more" "$(CHANGED=1 timeout 60 ./sim "$D/run.img" wait:3000 2>&1)" RESTART
s "and then it goes on" "$(CHANGED=1 UPDATED=1 timeout 60 ./sim "$D/run.img" wait:3500,expect:screen=0 2>&1)" done:
C=empty
t "a card without songs stays" "wait:4000,expect:text=SD card"
printf '%200s' x > "$D/junk.img"; truncate -s 40M "$D/junk.img"; C=junk
t "unreadable card: built-in" "expect:text=Built-in\$,play,$W,expect:nent=9,down,$W,wait:5000,expect:sel=2"
unset BUILTIN
C=many
F7="play,wait:300,$(down 3)play,$W,play,wait:400,expect:screen=100"
t "Music opens where the song is" "$F7,back,$W,back,$W,back,$W,expect:screen=0,play,$W,expect:screen=1,expect:sel=6,expect:text=Folder 7,shot:$P/many.ppm,gaps:0"
t "Back lands on the song playing" "$F7,wait:7000,back,$W,expect:screen=1,expect:nent=2,expect:sel=1,shot:$P/land.ppm"
C=card
t "power menu from a dark screen" "wait:33000,expect:dark,power,wait:500,expect:light,expect:text=Power off,back,wait:300,$SONG,wait:33000,expect:dark,power,wait:500,expect:text=Power off,back,$W,expect:speaker"
C=empty
t "card without songs" "play,$W,expect:screen=1,expect:text=No songs here,expect:text=Only MP3 and WAV,shot:$P/empty.ppm"
C=root
t "songs outside folders" "play,$W,expect:text=All songs,play,$W,expect:text=Songs,expect:notext=Other songs,shot:$P/root.ppm"
exit $bad
