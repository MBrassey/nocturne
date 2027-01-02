#!/bin/bash
# Opens every screen and chooses every entry, with and without music. menu_test.sh [directory for pictures]
# Screens: 0 home, 1 music, 2 Bluetooth, 3 device, 4 recorder, 5 style, 6 settings, 8 this song, 9 are you sure,
# 10 radio (radio_test.sh), 11 more, 12 one of its programs, 100 now playing.
cd "$(dirname "$0")" || exit 1
. ./checks.sh
export REDRAW=1 BTPAIRED=1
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
echo "Radio stations" >"$D/Radio.txt" # the radio's list, which is not one of the books
./sim "$D/card.img" put "$D/Radio.txt" /Radio.txt "$D/a.wav" /Music/Test/a.wav "$D/b.wav" /Music/Test/b.wav "$D/c.wav" /Music/Test/c.wav >/dev/null || exit 1
for c in empty root; do truncate -s 40M "$D/$c.img" && mkfs.fat -F 32 "$D/$c.img" >/dev/null || exit 1; done
./sim "$D/root.img" put "$D/a.wav" /a.wav >/dev/null || exit 1
truncate -s 200M "$D/many.img" && mkfs.fat -F 32 "$D/many.img" >/dev/null || exit 1
f=("$D/Radio.txt" /Radio.txt); for i in 1 2 3 4 5 6 7 8 9; do f+=("$D/s.wav" "/Music/Folder $i/one.wav" "$D/s.wav" "/Music/Folder $i/two.wav"); done
./sim "$D/many.img" put "${f[@]}" >/dev/null || exit 1
t() { WANT=done: check "$1" "" "wait:3500,$2"; } # name, steps; not switched off on the way
W=wait:1300
rep() { for ((i = 0; i < $1; i++)); do printf '%s' "$2"; done; }
down() { rep "$1" 'down,wait:120,'; }
SETTINGS="$(rep 5 next,wait:120,)play,wait:300,expect:screen=6," # from Home
SONG="play,wait:300,play,wait:300,play,wait:400,expect:screen=100"
for with in silent playing; do
	if [ $with = playing ]; then G="$SONG,back,wait:200,back,wait:200,back,wait:300,expect:screen=0,"; Q="gaps:0,expect:speaker"; else G=; Q=expect:quiet; fi
	tile() { # home, entry $1 highlighted
		echo -n "$G"
		for ((i = 0; i < $1; i++)); do echo -n "next,wait:120,"; done
	}
	for n in 0 1 2 3 4 5 6; do t "$with: home tile $n" "$(tile $n)expect:sel=$n,play,$W,shot:$P/$with-tile$n.ppm,back,wait:500"; done
	SET="$(tile 5)play,wait:300,expect:screen=6"
	for r in "${ROWS[@]}"; do
		at="expect:screen=6,expect:sel=$(row $r)" pic=shot:$P/$with-set-$r.ppm
		tile=$(tile_of $r); [[ $tile = [a-z]* ]] && tile=$(tile_of $tile)
		out="back,wait:300,expect:screen=6,until:text=Settings,expect:sel=$tile,back,wait:300,expect:screen=0,expect:sel=5,$Q"
		case $r in
		copy) t "$with: copying files, without a cable" "$SET,$(to copy)$at,play,$W,expect:screen=12,expect:text=Plug it in\$,expect:quiet,$pic,back,$W,$at,${out%5,$Q}$([ $with = playing ] && echo "2,expect:quiet,play,wait:900,expect:speaker" || echo 5)" ;;
		reset) t "$with: $r asks first" "$SET,$(to $r)$at,play,$W,expect:screen=9,expect:sel=0,$pic,play,$W,$at,$out" ;;
		leave) t "$with: what leaves the system lies behind a row that stays" "$SET,$(to $r)$at,play,$W,expect:screen=6,expect:sel=0,expect:on=Stay here\$,$pic,play,$W,$at,$out" ;;
		stay | original | usb) t "$with: $r is seen, and Back" "$SET,$(to $r)$at,$W,$pic,back,$W,expect:screen=6,expect:sel=$(row leave),$out" ;;
		own | card) t "$with: $r opens Files" "$SET,$(to $r)$at,play,$W,expect:screen=12,$pic,back,$W,$at,$out" ;;
		style) t "$with: every style" "$SET,$(to style)$at,play,wait:300,expect:screen=5,play,$W,down,play,$W,down,play,$W,$pic,expect:screen=5,back,$W,$at,$out" ;;
		about) t "$with: this player, and its version" "$SET,$(to about)$at,play,wait:900,expect:screen=12,expect:text=Nocturne ,$pic,play,$W,expect:screen=12,expect:text=Version\$,play,wait:900,expect:text=Nocturne ,back,$W,$at,$out" ;;
		language) t "$with: the languages" "$SET,$(to language)$at,play,wait:300,expect:screen=12,expect:text=English\$,play,$W,down,play,$W,$pic,back,$W,$at,$out" ;;
		*) t "$with: setting $r" "$SET,$(to $r)$at,$W,play,$W,$at,$pic,play,$W,play,$W,$at,$out" ;;
		esac
	done
	for n in 0 1 2 3 4; do t "$with: settings, tile $n" "$SET,expect:text=Settings,$(steps next $n)wait:300,expect:sel=$n,shot:$P/$with-set$n.ppm,play,$W,expect:sel=0,m,$W,down,$W,expect:notext=Settings,expect:sel=0,back,$W,expect:text=Settings,expect:sel=$n,prev,wait:300,$Q"; done
	t "$with: power menu, and back" "${G}power,$W,shot:$P/$with-power.ppm,m,wait:200,play,$W,expect:screen=0,$Q"
	t "$with: power menu, Back" "${G}power,$W,back,$W,expect:screen=0,$Q"
	t "$with: power menu closes itself" "${G}power,wait:33000,expect:screen=0,$Q"
	BT="$(tile 1)play,wait:4500,expect:screen=2,expect:bt=5,expect:sel=1"
	t "$with: disconnect, connect" "$BT,next,$W,expect:screen=3,expect:text=WH-1000XM5,shot:$P/$with-dev.ppm,play,$W,expect:bt=2,expect:screen=2,expect:quiet,play,wait:4500,expect:bt=5"
	t "$with: device menu, back" "$BT,next,$W,back,$W,expect:screen=2,expect:bt=5,next,$W,expect:screen=3,prev,$W,expect:screen=2,expect:bt=5"
	t "$with: forget, asks first" "$BT,next,$W,down,wait:200,play,$W,expect:screen=9,expect:text=WH-1000XM5,play,$W,expect:screen=3,expect:sel=1,expect:bt=5"
	t "$with: forget" "$BT,next,$W,down,wait:200,play,$W,down,wait:200,shot:$P/$with-forget.ppm,play,$W,expect:screen=2,expect:bt=2,expect:quiet,expect:devices=0,expect:text=Removed,expect:notext=Nothing found,expect:notext=Disconnected,shot:$P/$with-forgot.ppm"
	t "$with: find devices" "$BT,down,wait:200,play,wait:3000,shot:$P/$with-find.ppm,wait:15000,expect:screen=2"
	t "$with: Bluetooth off, on" "$BT,m,wait:200,expect:sel=0,play,$W,expect:bt=0,shot:$P/$with-btoff.ppm,play,wait:4500,expect:bt=5"
done
S="$SONG,m,$W,expect:screen=8"
for n in 0 1 2 3 4; do t "this song: entry $n" "$S,$(down $n)expect:sel=$n,play,$W,expect:screen=8,shot:$P/song$n.ppm,play,$W,back,wait:300,expect:screen=100,gaps:0,expect:speaker"; done
t "the sleep timer: its row shows what is set" "$S,$(down 2)play,$W,expect:on=15 min,shot:$P/sleep.ppm,play,$W,expect:on=30 min,play,$W,play,$W,expect:on=Off"
t "song at volume 0 shows the volume" "$(for i in {1..13}; do echo -n voldn,; done)wait:2000,$SONG,expect:text=0\$,shot:$P/volume0.ppm"
TONES=(Bass Rock Pop Jazz Classical "Hip hop" Dance Voice Clear Soft "My own" Off)
t "equalizer: all twelve, heard at once" "$S,$(down 3)$(for n in "${TONES[@]}"; do printf 'play,wait:300,expect:text=%s$,' "$n"; done)gaps:0,expect:speaker,shot:$P/tone.ppm"
t "the card's size, no built-in one" "$SETTINGS$(to card)$W,expect:text=0.2 GB\$,expect:text=Error 1\$"
t "original system: how to return" "$SETTINGS$(to original)$W,expect:screen=6,expect:text=switch off and on,shot:$P/original.ppm"
t "a held button does not interrupt the speaker" "$SONG,$W,expect:speaker,ladder:300,wait:900,expect:speaker,ladder:837,$W,expect:speaker,gaps:0"
t "a song chosen with a long press" "play,wait:300,play,wait:300,ladder:0,wait:1500,ladder:837,$W,expect:screen=100,expect:speaker"
t "this song: show in folder" "$S,$(down 7)play,$W,expect:screen=1,shot:$P/song4.ppm,play,$W,expect:screen=100,gaps:0,expect:speaker"
t "song: pause, next, prev, volume" "$SONG,play,$W,expect:quiet,play,$W,expect:speaker,next,$W,expect:speaker,prev,$W,expect:speaker,volup,$W,voldn,$W,shot:$P/song.ppm,expect:screen=100"
t "the amplifier rests while a song is paused" "$SONG,$W,expect:amp=1,play,wait:3000,expect:amp=0,expect:quiet,play,$W,expect:amp=1,expect:speaker"
t "record, mark, pause, save, listen" "next,next,next,next,wait:200,prev,wait:200,expect:sel=3,$REC,$W,expect:screen=12,play,$W,expect:screen=4,m,wait:400,shot:$P/rec1.ppm,play,$W,shot:$P/rec2.ppm,play,$W,back,$W,expect:screen=12,expect:text=Saved\$,expect:text=Memo 1\$,shot:$P/rec3.ppm,play,$W,expect:screen=100,expect:speaker,shot:$P/rec4.ppm,back,$W,expect:screen=12,back,$W,back,$W,expect:screen=0"
ON="next,play,wait:4500,expect:bt=5,back,wait:200,prev,$SONG,expect:headphones"
t "power menu on headphones" "$ON,power,$W,m,play,$W,expect:headphones,expect:bt=5,gaps:0"
t "headphones lost under power menu" "$ON,power,$W,btaway:1,wait:300,m,play,$W,expect:quiet,wait:3000,expect:quiet"
t "phones pulled under power menu" "ladder:660,$SONG,power,$W,ladder:837,wait:500,m,play,$W,expect:quiet,wait:3000,expect:quiet,play,$W,expect:speaker"
t "going over to another device" "next,play,wait:4500,expect:bt=5,down,play,wait:2500,play,wait:300,expect:text=Connecting,shot:$P/other.ppm,wait:3500,expect:bt=5"
t "known headphones do not answer" "btaway:1,next,play,wait:9000,expect:bt=2,expect:text=No answer,shot:$P/btfail.ppm"
t "search finds nothing" "next,play,wait:4500,next,$W,down,play,$W,down,play,$W,expect:devices=0,btaway:1,play,wait:2500,expect:notext=Nothing found,wait:9000,expect:bt=2,expect:text=Nothing found,shot:$P/btnone.ppm"
t "device menu follows a loss" "next,play,wait:4500,expect:bt=5,next,$W,btaway:1,wait:3000,expect:screen=3"
t "paused stays paused" "$SONG,play,$W,power,$W,m,play,$W,expect:quiet"
t "sleep timer ends in the recorder" "$S,$(down 2)play,$W,back,wait:300,back,wait:200,back,wait:200,back,wait:300,expect:screen=0,$(down 2)$REC,$W,play,$W,expect:screen=4,wait:1000000,expect:screen=4,voldn,back,wait:3000,expect:screen=12,expect:text=Saved\$"
# left alone, it switches itself off: after half an hour, or what Settings says, counted from the last button, sound or cable
HOLD=$'Hold \xee\x80\x81 to unlock' # the sign of the button Back, U+E001
LOCK="power,$W,down,wait:200,shot:$P/lock.ppm,expect:text=$HOLD,play,$W" # and any button but a held Back does nothing
off() { WANT="POWER OFF" check "$1" "" "wait:3500,$2"; }
TEN="$SETTINGS$(to idle)$(rep 3 play,wait:300,)expect:on=10 min\$,back,$W,back,$W,$(rep 5 prev,wait:120,)expect:sel=0,"
t "left alone for nearly half an hour" "wait:1790000,expect:dark"
off "left alone for half an hour" "wait:1801000"
t "never, if so wished" "$SETTINGS$(to idle)$(rep 2 play,wait:300,)expect:on=No\$,wait:4000000,expect:dark"
t "on the cable it stays on, and lit" "${TEN}usb:1,wait:1300000,expect:light,expect:screen=12,usb:0,wait:590000,expect:dark"
off "..until ten minutes after that" "${TEN}usb:1,wait:1300000,usb:0,wait:602000"
t "a button starts the time afresh" "${TEN}wait:590000,voldn,wait:590000,expect:dark"
t "music goes on, and a pause may last ten minutes" "$TEN$SONG,wait:650000,expect:dark,expect:speaker,gaps:0,play,wait:590000,expect:quiet"
off "..not longer" "$TEN$SONG,wait:650000,play,wait:602000"
t "the recorder goes dark, a button lights it" "$(down 2)$REC,$W,expect:screen=12,wait:35000,expect:dark,play,$W,expect:light,expect:screen=12,play,$W,expect:screen=4,expect:text=Save\$,wait:35000,expect:dark,m,$W,expect:light,expect:text=Save\$,m,$W,wait:35000,expect:dark,voldn,back,$W,expect:text=Memo 1\$,wait:900,expect:text=1\$"
t "a dark recorder says what went wrong" "$(down 2)$REC,$W,play,wait:35000,expect:dark,cardout,wait:3000,expect:light,expect:text=Memo 1"
t "a long recording is not cut off" "${TEN}$(down 2)$REC,$W,play,wait:650000,expect:dark,voldn,wait:1300,expect:screen=4,back,wait:900,expect:text=10:5"
off "locked, with presses in a pocket" "$TEN$LOCK,$(rep 11 play,wait:58000,)wait:1"
off "the recorder, left open" "${TEN}$(down 2)$REC,$W,expect:screen=12,wait:602000"
t "Play button" "playflag:1,wait:300,expect:screen=0,playflag:200,wait:600,expect:screen=1,playflag:2500,wait:3000,expect:screen=1,playflag:1,wait:300,expect:screen=1"
t "card pulled out: its song waits" "$SONG,back,$W,back,$W,back,$W,expect:screen=0,cardout,wait:9000,expect:quiet,expect:sel=0,next,next,wait:200,expect:sel=2,play,$W,expect:screen=1,expect:text=Put the card back in"
RECORDER="$(down 2)$REC,$W,expect:screen=12"
t "card pulled out before a recording" "$RECORDER,cardout,wait:4000,expect:screen=12,expect:text=Card removed,expect:text=Insert an SD card\$"
t "card pulled out while recording" "$RECORDER,play,wait:60000,cardout,wait:3000,expect:screen=4,expect:text=Card removed,expect:text=Saved up to 0:4,expect:text=The last ,shot:$P/recpull.ppm,back,wait:3000,expect:screen=12,expect:text=Insert an SD card\$"
t "card pulled out after a recording" "$RECORDER,play,wait:5000,back,$W,expect:text=Memo 1\$,expect:text=Saved\$,cardout,wait:500,play,wait:3000,expect:quiet,expect:screen=12,expect:text=Insert an SD card\$"
t "card pulled out while playing" "$SONG,cardout,wait:4000,expect:text=Card removed,expect:notext=Can't play file,shot:$P/cardout.ppm"
# the built-in storage is there as well: both are shown together, and a card may come and go
export BUILTIN="$D/own.img" MTOOLS_SKIP_CHECK=1 # formatted as the maker does it
truncate -s 200M "$BUILTIN" && mkfs.fat -S 1024 -F 32 "$BUILTIN" >/dev/null && mmd -i "$BUILTIN" ::Music || exit 1
for i in 1 2 3 4 5 6 7 8 9; do mmd -i "$BUILTIN" "::Music/Folder $i" && mcopy -i "$BUILTIN" "$D/$([ $i = 1 ] && echo a || echo s).wav" "::Music/Folder $i/one.wav" && mcopy -i "$BUILTIN" "$D/s.wav" "::Music/Folder $i/two.wav" || exit 1; done
t "both: all music, 10 folders" "expect:stores=3,play,$W,expect:screen=1,expect:nent=10,$(rep 4 down,wait:120,)next,wait:300,expect:sel=9,expect:text=Test,shot:$P/both.ppm"
t "both: sizes in Settings" "$SETTINGS$(to card)$W,expect:text=0.2 GB\$,expect:notext=None,shot:$P/sizes.ppm"
t "both: a song from the card" "play,$W,$(rep 9 next,wait:120,)play,$W,expect:nent=3,play,$W,expect:screen=100,expect:speaker,back,$W,back,$W,expect:nent=10,expect:sel=9"
t "both: a song from the player" "play,$W,play,$W,expect:nent=2,play,$W,expect:screen=100,expect:speaker,back,$W,back,$W,expect:nent=10,expect:sel=0"
t "card pulled out: built-in stays" "cardout,wait:2500,expect:text=Card removed,wait:300,expect:stores=2,play,$W,expect:screen=1,expect:nent=9,wait:2500,expect:nent=9"
t "card pulled out in Music" "play,$W,expect:nent=10,cardout,wait:2500,expect:screen=1,expect:nent=9"
t "card pulled out in one of its folders" "play,$W,$(rep 9 next,wait:120,)play,$W,expect:nent=3,cardout,wait:2500,expect:screen=1,expect:nent=9"
t "card pulled out in a built-in folder" "play,$W,play,$W,expect:nent=2,cardout,wait:2500,expect:screen=1,expect:nent=2,play,$W,expect:screen=100,expect:speaker"
# nothing can be written into the player, and it has started anew four times for that: its songs are not to be read any more, and a card comes
WANT=done: check "card put in, and the built-in folder on show is gone" "BUILTIN_WRITE=0 LASTHOW=9:3" "wait:3500,cardout,wait:2500,play,$W,next,wait:120,play,$W,expect:nent=2,down,wait:120,play,$W,expect:screen=100,back,$W,expect:sel=1,shut:3,wait:7000,expect:quiet,cardin,wait:3000,expect:screen=1,expect:nent=0,expect:sel=0,play,$W,back,$W,expect:nent=1,expect:text=Test"
t "card pulled out, options of a built-in song open" "$SONG,m,$W,expect:screen=8,cardout,wait:4000,expect:text=Card removed,back,$W,expect:screen=100,back,$W,expect:screen=1,expect:nent=2,wait:2500,expect:nent=2"
t "card put in, options of a built-in song open" "cardout,wait:2500,$SONG,m,$W,expect:screen=8,cardin,wait:4000,back,$W,expect:screen=100,back,$W,expect:screen=1,expect:nent=2,wait:2500,expect:nent=2"
CARDSONG="play,$W,$(rep 9 next,wait:120,)play,$W,play,wait:400,expect:screen=100"
t "card pulled out while its song pauses" "$CARDSONG,play,$W,cardout,wait:2500,expect:quiet,back,$W,back,$W,expect:screen=0,play,$W,expect:nent=9"
t "card pulled out while its song plays" "$CARDSONG,cardout,wait:9000,expect:quiet,back,$W,expect:screen=0,play,$W,expect:nent=9,play,$W,play,wait:1000,expect:screen=100,expect:speaker"
t "built-in song does not mind the card" "$SONG,wait:1000,cardout,wait:1500,expect:speaker,gaps:0,cardin,wait:2500,expect:speaker,gaps:0,expect:screen=100"
t "..nor on another screen" "$SONG,back,$W,back,$W,back,$W,expect:screen=0,cardout,wait:2500,expect:text=Card removed,expect:speaker,cardin,wait:2500,expect:text=Card ready,expect:speaker,gaps:0"
t "card put in" "cardout,wait:2500,expect:stores=2,cardin,wait:2500,expect:text=Card ready,wait:200,expect:stores=3,play,$W,expect:nent=10"
t "a card that never gets ready does not hold everything up" "cardout,wait:2500,cardstuck,wait:16000,expect:light,expect:stores=2,cardin,next,wait:13000,expect:stores=3,prev,wait:200,play,$W,expect:nent=10"
cp --reflink=auto "$D/many.img" "$D/other.img"
t "card exchanged quickly" "play,$W,expect:nent=10,wait:900,card:$D/other.img,wait:3000,expect:nent=18,expect:text=Folder 1,next,wait:300,expect:sel=1"
t "card exchanged while its song pauses" "$CARDSONG,play,$W,card:$D/other.img,wait:3500,expect:quiet,back,$W,back,$W,expect:nent=18"
t "the same card put back quickly" "play,$W,expect:nent=10,down,wait:900,cardout,wait:300,cardin,wait:3000,expect:nent=10,expect:text=Card ready"
# More: each entry opens, and leads back to where it was opened
for n in photos videos books; do t "more: $n, none there" "$(down 2)play,$W,expect:screen=11,$(to_entry $n)play,$W,expect:screen=1,expect:text=No $n yet\$,expect:text=Copy files\$,shot:$P/no$n.ppm,play,$W,expect:screen=12,expect:text=Plug it in\$,back,$W,expect:screen=1,back,$W,expect:screen=11,$(at_entry $n),back,$W,expect:screen=0,expect:sel=3"; done
CLOCK="$(down 2)expect:sel=3,play,$W,shot:$P/more.ppm,$(to_entry clock)play,$W,"
t "more: the clock" "${CLOCK}expect:screen=12,back,$W,expect:screen=11,$(at_entry clock),back,$W,expect:screen=0"
t "more, with a song" "$SONG,back,$W,back,$W,back,$W,${CLOCK}expect:screen=12,wait:3000,back,$W,back,$W,expect:screen=0,gaps:0,expect:speaker"
WANT=done: check "a program that cannot be read" NOPROGRAM=1 "wait:3500,${CLOCK}expect:screen=11,expect:text=Can't open,play,$W,expect:screen=11,back,$W,expect:screen=0,prev,$W,prev,$W,prev,$W,expect:sel=0,play,$W,expect:nent=10"
WANT=done: check "nor the recorder" NOPROGRAM=1 "wait:3500,$(down 2)$REC,$W,expect:screen=11,expect:text=Can't open,back,$W,expect:screen=0"
t "recorder needs a card" "cardout,wait:2500,$(down 2)$REC,$W,expect:screen=12,expect:text=Insert an SD card\$,play,$W,expect:screen=12,expect:text=Insert an SD card\$"
recovery="$SONG,play,$W,back,$W,back,$W,back,$W,expect:screen=0,$SETTINGS$(to usb)expect:on=USB recovery\$,play,wait:3000"
WANT="USB RECOVERY\$" check "USB recovery with a song loaded" "" "wait:3500,usb:1,$recovery"
WANT="USB RECOVERY\$" check "USB recovery waits for the cable" "" "wait:3500,$recovery,expect:text=Plug it in,wait:4000,usb:1,wait:3000"
WANT=done: check "USB recovery without a cable" "" "wait:3500,$recovery,expect:text=Plug it in,back,$W,expect:screen=6,expect:text=USB recovery"
WANT=done: check "USB recovery: no cable for long" "" "wait:3500,$recovery,wait:121000,expect:screen=6"
# a list of buttons left in memory by a computer (trial.h): 5 s Play, 1 s Play, 1 s Play, a minute of music
TUNE=0xfa6,0x326,0x326,0xbb80
WANT="trial 1 after 4 buttons: USB RECOVERY\$" check "trial: buttons, then USB recovery" TRIAL=0,$TUNE "wait:3000,usb:1,wait:4500,expect:screen=100,wait:30000,expect:speaker,wait:40000"
WANT="trial 2 after 0 buttons: USB RECOVERY\$" check "trial: broken off by a restart" TRIAL=1,$TUNE "usb:1,wait:9000"
WANT=done: check "trial: no cable" TRIAL=0,0x326 "wait:9000,expect:text=Plug it in,wait:125000,expect:screen=0,gaps:0"
# the first start after an installation restarts once, and only once
# nand.h says 43: tables changed, 45: one lost; crash.h says 1: switched off, 6: after an installation, 9: after a repair
WANT=RESTART check "first start: once more" CHANGED=43 wait:3000
WANT=done: check "and then it goes on" "CHANGED=43 LASTHOW=6" wait:3500,expect:screen=0
WANT=RESTART check "a lost table: once more" "CHANGED=45 LASTHOW=1" wait:3000
WANT=RESTART check "..also right after an installation" "CHANGED=45 LASTHOW=6" wait:3000
WANT=RESTART check "..and with the third start, too" "CHANGED=45 LASTHOW=9:2" wait:3000
WANT=done: check "..but not for ever" "CHANGED=45 LASTHOW=9:3" wait:3500,expect:screen=0
# an update cannot be read without that storage: then the installed version runs instead (update.h)
WANT=RESTART check "an update and a lost table: once more" "UPDATE=155648 CHANGED=45 LASTHOW=9:2" wait:3000
WANT="REBOOT INSTALLED, LASTHOW=9:4" check "..and then the installed version" "UPDATE=155648 CHANGED=45 LASTHOW=9:3" wait:3000
WANT=done: check "..which does not begin all that again" "CHANGED=45 LASTHOW=9:4" wait:3500,expect:screen=0
WANT="REBOOT INSTALLED, LASTHOW=9:4" check "an update, and the storage is refused for good" "UPDATE=155648 CHANGED=31" wait:3000
# something could not be saved: a new start opens the storage again, but only when nobody looks, and nothing is open, sounds or pauses
OWN=BUILTIN_WRITE=0
WANT="for the storage, in the dark" check "closed: a new start, but not before it is dark" $OWN "wait:3500,shut,wait:25000,expect:light,expect:screen=0,wait:9000"
WANT=done: check "..not beside a song" $OWN "wait:3500,$SONG,shut,wait:90000,expect:dark,expect:speaker"
WANT=done: check "..nor beside one that pauses" $OWN "wait:3500,$SONG,play,$W,shut,wait:90000,expect:dark,expect:quiet,play,$W,expect:speaker"
WANT=done: check "..nor beside a program" $OWN "wait:3500,${CLOCK}expect:screen=12,shut,wait:90000,expect:dark,expect:screen=12"
WANT="for the storage, in the dark" check "..but once that is closed" $OWN "wait:3500,${CLOCK}expect:screen=12,shut,wait:90000,expect:dark,next,$W,expect:light,back,$W,expect:screen=11,wait:25000,expect:light,wait:9000"
WANT=done: check "..and not if that does not help" $OWN "wait:3500,shut:-6,wait:90000,expect:dark,play,$W,expect:light"
WANT=done: check "such a start stays dark and quiet" "$OWN LASTHOW=9:256" "wait:300,expect:dark,expect:quiet,wait:9000,expect:dark,expect:quiet,next,$W,expect:light,expect:screen=0,expect:quiet"
C=empty
t "a card without songs beside it" "wait:4000,expect:stores=3,play,$W,expect:nent=9"
printf '%200s' x > "$D/junk.img"; truncate -s 40M "$D/junk.img"; C=junk
t "unreadable card: built-in" "wait:2500,expect:text=Can't read card,wait:200,expect:stores=2,play,$W,expect:nent=9,down,$W,wait:5000,expect:sel=2,back,$W,$SETTINGS$(to card)$W,expect:text=Error"
# folders without anything to play are not shown, however they are nested; those with songs further down are
export BUILTIN="$D/bare.img"
truncate -s 80M "$BUILTIN" && mkfs.fat -S 1024 -F 32 "$BUILTIN" >/dev/null || exit 1
for f in "Customize Playlist" "Customize Playlist/Playlist_1" Photos Deep Deep/a Deep/a/b Empty Music Music/Own; do mmd -i "$BUILTIN" "::$f" || exit 1; done
echo x > "$D/p.txt"; mcopy -i "$BUILTIN" "$D/p.txt" ::Photos/p.txt && mcopy -i "$BUILTIN" "$D/s.wav" ::Deep/a/b/s.wav && mcopy -i "$BUILTIN" "$D/s.wav" ::Music/Own/s.wav || exit 1
C=empty
t "folders without music are hidden" "play,$W,expect:screen=1,expect:nent=2,expect:text=Deep,expect:text=Own,shot:$P/bare.ppm,next,play,$W,play,$W,expect:screen=100"
# songs beside the folders, on both, are one list; without the card it is shorter
export BUILTIN="$D/loose.img"
truncate -s 80M "$BUILTIN" && mkfs.fat -S 1024 -F 32 "$BUILTIN" >/dev/null && mcopy -i "$BUILTIN" "$D/a.wav" ::Alpha.wav && mcopy -i "$BUILTIN" "$D/s.wav" ::Charlie.wav || exit 1
truncate -s 40M "$D/beside.img" && mkfs.fat -F 32 "$D/beside.img" >/dev/null && ./sim "$D/beside.img" put "$D/s.wav" /Bravo.wav "$D/s.wav" /Delta.wav >/dev/null || exit 1
C=beside
t "card pulled out over the common list" "play,$W,play,$W,expect:nent=4,play,$W,expect:screen=100,expect:text=Alpha,m,$W,expect:screen=8,cardout,wait:4000,back,$W,back,wait:3000,expect:screen=1,expect:nent=2,expect:sel=0,expect:text=Charlie,back,$W,expect:nent=1,play,$W,expect:nent=2,gaps:0,expect:speaker"
# recordings of both are one list, too, and one follows the other; the same name may be there twice
export BUILTIN="$D/memos.img" BUILTIN_WRITE=0
truncate -s 80M "$BUILTIN" && mkfs.fat -S 1024 -F 32 "$BUILTIN" >/dev/null && mmd -i "$BUILTIN" ::REC ::REC/Old && mcopy -i "$BUILTIN" "$D/s.wav" ::REC/Old/x.wav || exit 1
mcopy -i "$BUILTIN" "$D/s.wav" ::REC/MEMO0002.WAV && mcopy -i "$BUILTIN" "$D/a.wav" ::REC/MEMO0004.WAV || exit 1
truncate -s 40M "$D/memos1.img" && mkfs.fat -F 32 "$D/memos1.img" >/dev/null || exit 1
./sim "$D/memos1.img" put "$D/s.wav" /REC/MEMO0001.WAV "$D/s.wav" /REC/MEMO0002.WAV "$D/s.wav" /REC/MEMO0003.WAV >/dev/null || exit 1
C=memos1
MEMOS="play,$W,expect:nent=1,expect:text=Memos,play,$W,expect:screen=1,expect:nent=6"
OWNMEMO="$MEMOS,$(rep 5 down,wait:120,)play,wait:400,expect:screen=100,expect:text=Memo 4\$"
t "memos of both" "$MEMOS,expect:text=Memos,expect:text=Memo 1\$,down,wait:200,shot:$P/memos.ppm,back,$W,expect:nent=1,expect:text=Memos"
t "one memo after the other" "$MEMOS,down,wait:200,play,wait:400,expect:screen=100,expect:text=Memo 1\$,wait:5200,expect:text=Memo 2\$,wait:5200,expect:text=Memo 2\$,wait:5200,expect:text=Memo 3\$,wait:5200,expect:text=Memo 4\$,back,$W,expect:nent=6,expect:sel=5,back,$W,expect:nent=1"
t "to the next memo and back" "$OWNMEMO,prev,wait:600,expect:text=Memo 3\$,next,wait:600,expect:text=Memo 4\$,back,$W,expect:nent=6,expect:sel=5,back,$W,back,$W,expect:screen=0,play,$W,expect:nent=1,play,$W,expect:nent=6,expect:sel=5"
t "a folder among the memos" "$MEMOS,play,$W,expect:nent=1,expect:text=Old,play,wait:400,expect:screen=100,back,$W,back,$W,expect:nent=6,expect:sel=0,back,$W,expect:nent=1"
t "memos: the card is pulled out" "$MEMOS,cardout,wait:2500,expect:screen=1,expect:nent=1,play,$W,expect:nent=3"
t "a memo in the player does not mind the card" "$OWNMEMO,cardout,wait:4000,expect:speaker,gaps:0,cardin,wait:4000,expect:speaker,gaps:0,back,wait:3000,expect:screen=1,expect:nent=1,play,$W,expect:nent=6,expect:speaker,gaps:0"
t "a memo without a card" "cardout,wait:2500,play,$W,play,$W,expect:nent=3,down,wait:200,down,wait:200,play,wait:400,expect:screen=100,expect:text=Memo 4\$,wait:3000,expect:speaker,gaps:0"
LISTED="$(down 2)$REC,$W,expect:screen=12,wait:1000,expect:notext=Delete"
RECORD="play,$W,expect:screen=4,expect:text=Memo 5\$"
MUSIC="back,$W,back,$W,expect:screen=0,$(rep 3 prev,wait:120,)play,$W,expect:text=Memos,play,$W"
t "recording on the card" "$LISTED,shot:$P/rec-list.ppm,$RECORD,wait:3000,shot:$P/rec-on.ppm,back,$W,expect:text=Saved\$,$MUSIC,expect:nent=7"
t "recording without a card" "cardout,wait:2500,$LISTED,$RECORD,wait:3000,play,$W,shot:$P/rec-pause.ppm,play,wait:3000,back,$W,expect:text=Saved\$,shot:$P/rec-saved.ppm,play,wait:1000,expect:screen=100,expect:text=Memo 5\$,back,$W,expect:screen=12,$MUSIC,expect:nent=4"
t "card pulled out before a recording: the next is in the player" "$LISTED,cardout,wait:4000,expect:screen=12,expect:text=Card removed,$RECORD,wait:3000,back,$W,expect:text=Memo 5\$,expect:text=Saved\$"
# until the card has started nothing is written: that may take longer than there is room for what is heard, and then it says so
t "card put in during a recording in the player" "cardout,wait:2500,$LISTED,$RECORD,wait:3000,cardin,wait:3000,back,$W,expect:text=Saved,wait:3000,expect:text=Card ready,$MUSIC,expect:nent=7"
unset BUILTIN BUILTIN_WRITE
C=junk
t "unreadable card, nothing else" "wait:2500,expect:text=Bad card\$,play,$W,expect:screen=1,expect:text=Can't read card\$,expect:text=SD card\$,shot:$P/junk.ppm"
C=many
F7="play,wait:300,$(down 3)play,$W,play,wait:400,expect:screen=100"
t "Music opens where the song is" "$F7,back,$W,back,$W,back,$W,expect:screen=0,play,$W,expect:screen=1,expect:sel=6,expect:text=Folder 7,shot:$P/many.ppm,gaps:0"
t "Back lands on the song playing" "$F7,wait:7000,back,$W,expect:screen=1,expect:nent=2,expect:sel=1,shot:$P/land.ppm"
C=card
# locked buttons
t "locked: on Home" "$LOCK,expect:text=$HOLD,expect:screen=0,wait:3000,next,wait:300,expect:sel=0,expect:text=$HOLD,wait:1500,play,$W,expect:screen=0,volup,$W,expect:notext=13\$,power,$W,expect:text=Unlocked,expect:screen=0,wait:3000,next,$W,expect:sel=1,power,$W,expect:text=Power off,back"
t "locked: a song goes on" "$SONG,$LOCK,expect:screen=100,wait:1500,next,wait:1500,play,wait:1500,back,wait:1500,m,$W,expect:screen=100,expect:speaker,gaps:0,power,$W,expect:screen=100,play,$W,expect:quiet"
t "locked: lit for a moment only" "$LOCK,wait:33000,expect:dark,play,$W,expect:light,expect:text=$HOLD,wait:3500,expect:dark,$(rep 18 down,wait:100,)expect:light,wait:3500,expect:dark,power,$W,expect:text=Unlocked,wait:20000,expect:light"
t "locked: the headphones' own buttons work" "$ON,$LOCK,expect:screen=100,btkey:46,wait:300,expect:quiet,btkey:44,wait:300,expect:headphones,wait:33000,expect:dark,btkey:46,wait:300,expect:quiet,expect:dark"
t "locked: in the menus" "$SETTINGS$LOCK,expect:screen=6,down,$W,expect:sel=0,power,$W,down,$W,expect:sel=2"
t "locked: a recording goes on" "$(down 2)$REC,$W,play,$W,$LOCK,expect:screen=4,wait:1500,play,wait:1500,back,wait:1500,expect:screen=4,expect:text=$HOLD,power,$W,back,$W,expect:text=Memo 1\$"
NIGHT="wait:33000,expect:dark" LIGHT="wait:900,expect:lit<180"
t "in the dark a key is heard first, then the light comes" "$SONG,$NIGHT,play,$LIGHT,expect:hush<40,$NIGHT,play,$LIGHT,expect:speaker,$NIGHT,volup,wait:60,expect:loud>142,$LIGHT,expect:text=13\$,$NIGHT,next,$LIGHT,expect:text=b\$,back,$W,back,$W,back,$W,expect:screen=0,$NIGHT,voldn,wait:60,expect:loud<143,$LIGHT,expect:text=12\$,expect:speaker,gaps:0"
t "power menu from a dark screen" "wait:33000,expect:dark,power,wait:500,expect:light,expect:text=Power off,back,wait:300,$SONG,wait:33000,expect:dark,power,wait:500,expect:text=Power off,back,$W,expect:speaker"
t "after the power menu the time of the light begins anew" "power,wait:24000,back,wait:24000,expect:light,wait:9000,expect:dark"
t "..and so does that of the page about charging" "usb:1,wait:1000,power,wait:15000,back,$W,expect:screen=0,wait:12000,expect:screen=12"
C=empty
t "nothing to play anywhere" "play,$W,expect:screen=1,expect:text=No music yet\$,expect:text=Copy files\$,shot:$P/empty.ppm,play,$W,expect:screen=12,expect:text=Plug it in\$,back,$W,expect:screen=1,expect:text=No music yet"
truncate -s 40M "$D/hollow.img" && mkfs.fat -F 32 "$D/hollow.img" >/dev/null && mmd -i "$D/hollow.img" ::Music ::Music/Empty ::Music/Full && mcopy -i "$D/hollow.img" "$D/s.wav" ::Music/Full/s.wav || exit 1
C=hollow
t "a folder without songs" "play,$W,expect:nent=2,play,$W,expect:text=No songs here,expect:text=It plays MP3,expect:text=APE and WAV,shot:$P/hollow.ppm,back,$W,expect:nent=2"
# shellcheck disable=SC2034 # for checks.sh
C=root
t "songs outside folders" "play,$W,expect:text=All songs,play,$W,expect:text=Songs,expect:notext=Others,shot:$P/root.ppm"
finish
