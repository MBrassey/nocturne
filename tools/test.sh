#!/bin/bash
# Runs every test, side by side: tools/test.sh [name]... (default: all). Builds first; a few minutes on a fast computer.
# tools/test.sh @NAME: one of the groups below, @others: whatever is in none of them. --groups: their names (.github/workflows/test.yml)
# "flash" is flash-1 to flash-4: a quarter of all steps each, and "life" life-1 to life-4. "lang" is lang-1 and lang-2: half of the languages each. "startup" has two halves, too.
#
#   JOBS=N     simulators at a time within one test (6)       SEED=N   other random numbers (1)
#   TESTS=N    tests at a time (a third of the processors)    ROUNDS=N   installations with random trouble (6). From 24 on twice as many lives, too
#   LOGS=DIR   where the output of each goes (a new folder)   PYTHON=  one with the unicorn module, for the emulated player
#   ORIGINAL=, BOOTRECORD=   the player's own firmware and its unpacked second boot record, for the tests that need them;
#   RECORD=                  the same record as it lies in the player, with its picture (tools/bootlogo.py): whole starts with the safety net.
#                            They are the maker's, and not part of this project
#   PARTS=DIR  what an installation has saved of the player on this computer; if there, the original firmware is installed over
#              and restored as well (~/.local/share/nocturne/parts)
cd "$(dirname "$0")/.." || exit 1
declare -A group=( # none may take longer than twenty minutes on GitHub: after thirty it is ended
	[sound]="gap codec fuzz wma ogg tone names order around folders lists lyrics"
	[screens]="redraw monkey menu ways aside onebutton design themes looks light view space screen bt radio"
	[programs]="books epub jacket photos videos text convert"
	[collections]="library large findmusic"
	[more-programs]="record memo memos encoder quiet tape stations clock clockown alarms steps system pulse"
	[voices]="voice voices"
	[storage]="files rename cut card size closed weak kept version big volume twins" [cut-off]="claim"
	[installer]="kinds host boot parts start page" [starts-1]="startup-1" [starts-2]="startup-2"
	[speed]="tempo places knock" [seam]="seam"
	[interrupted-1]="flash-1" [interrupted-2]="flash-2" [interrupted-3]="flash-3" [interrupted-4]="flash-4"
	[cable]="usb usbtest live drive drives send shot memotest ripple pieces" [repair]="mend remedy chips net" [languages-1]="lang-1" [languages-2]="lang-2"
	[life-1]="life-1" [life-2]="life-2" [life-3]="life-3" [life-4]="life-4"
)
want=" " rest=
for t; do
	case $t in
	--groups) echo "${!group[*]} others"; exit ;;
	@others) rest=" ${group[*]} " ;;
	@*) want+="${group[${t#@}]?there is no such group} " ;;
	*) want+="$t " ;;
	esac
done
LOGS=${LOGS:-$(mktemp -d)}; mkdir -p "$LOGS/pictures" && LOGS=$(cd "$LOGS" && pwd) || exit 1
PY=${PYTHON:-python3}; JOBS=${JOBS:-6}; SEED=${SEED:-1}
export JOBS PYTHONHASHSEED=0 # sets have the same order every time
export -n ROUNDS # those of the installations: photos_test.py has rounds, too
PARTS=${PARTS-$HOME/.local/share/nocturne/parts}
QEMU=${QEMU:-qemu-system-arm}

chosen() { [ "$want$rest" = " " ] || [[ $want = *" $1 "* || $want = *" ${1%-*} "* ]] || { [ -n "$rest" ] && [[ $rest != *" $1 "* ]]; }; }

built=(sim) # and what the chosen ones run besides
for t in fuzz:fuzz codec:fuzz ogg:fuzz wma:fuzz tempo:fuzz places:places_fuzz names:names findmusic:names books:pages epub:epub jacket:epub convert:pages convert:epub photos:photo art:art volume:volume claim:claim; do ! chosen "${t%:*}" || built+=("${t#*:}"); done
make -j8 -C os all >/dev/null && make -j8 -C sim "${built[@]}" >/dev/null || exit 1

at_once=${TESTS:-$((($(nproc) + 2) / 3))}
mkfifo "$LOGS/turn" && exec 3<>"$LOGS/turn" && rm "$LOGS/turn" && printf "%${at_once}s" | tr ' ' '\n' >&3
# run NAME WHAT_IT_NEEDS COMMAND...
run() {
	local name=$1 needs=$2 t s=ok
	shift 2
	chosen "$name" || return
	if [ -n "$needs" ]; then
		echo "skip  $name: needs $needs" | tee -a "$LOGS/summary"
		return
	fi
	read -r -u 3
	t=$SECONDS
	export FOUND=$LOGS/$name.found # what the sanitizers find: sim/limit.h
	nice "$@" >"$LOGS/$name" 2>&1 3>&- || s=FAIL
	echo >&3
	cat "$FOUND".* >>"$LOGS/$name" 2>/dev/null && rm "$FOUND".*
	grep -qE '^FAIL|runtime error: |ERROR: .*Sanitizer' "$LOGS/$name" && s=FAIL # also if the test did not look at how a program ended
	printf '%-5s %-8s %4d checks, %d s\n' $s "$name" "$(grep -cE '^(ok|PASS)|all passed' "$LOGS/$name")" $((SECONDS - t)) | tee -a "$LOGS/summary"
	[ $s = ok ] || { grep -A2 -E 'FAIL|rror' "$LOGS/$name" | uniq | head -12 | cut -c1-300 | sed 's/^/        /'; touch "$LOGS/failed"; }
}
sim() { (cd sim && run "$@"); }

rm -f "$LOGS/failed" "$LOGS/summary"
unicorn=; $PY -c 'import unicorn' 2>/dev/null || unicorn="the unicorn module for Python"
both=$unicorn; $PY -c 'import numpy' 2>/dev/null || both="the unicorn and numpy modules for Python"
maker=$unicorn; [ -r "$ORIGINAL" ] && [ -r "$BOOTRECORD" ] || maker="ORIGINAL and BOOTRECORD"
qemu=; command -v "$QEMU" >/dev/null || qemu="$QEMU"

sim menu "" bash menu_test.sh "$LOGS/pictures" &
sim bt "" bash bt_test.sh &
sim radio "" bash radio_test.sh &
sim gap "" env NOISE="${NOISE:-$SEED}" bash gap_test.sh &
sim redraw "" bash redraw_test.sh "$SEED" 2500 &
sim monkey "" bash monkey_test.sh "$SEED" 400 &
sim wma "" python3 wma_test.py &
sim fuzz "" python3 fuzz_test.py 3000x "$SEED" &
for t in screen design themes looks light view space order around folders lists lyrics longest codec card size closed weak kept record memo memos encoder quiet voice voices cut tone names library large findmusic clock alarms stations tape books epub jacket photos videos steps system pulse art aside usb ripple drive version ways onebutton tempo places knock seam twins; do sim $t "" python3 ${t}_test.py & done
for i in 1 2; do sim lang-$i "" python3 lang_test.py --part=$i/2 & done
[ "${ROUNDS:-6}" -lt 24 ] || export LIVES="${LIVES:-480}"
for i in 1 2 3 4; do sim life-$i "" env PART=$i/4 SEED="$SEED" python3 life_test.py & done
sim files "" python3 files_test.py &
sim rename "" python3 rename_test.py &
sim big "" python3 big_test.py &
sim volume "" python3 volume_test.py "$SEED" &
sim claim "" python3 claim_test.py "$SEED" &
sim clockown "" env OWN=1 python3 clock_test.py &
sim pieces "" python3 space_test.py --pieces &
sim text "" env PICTURES="$LOGS/pictures" python3 text_test.py &
sim ogg "" python3 ogg_test.py &
run host "" make -j"$JOBS" -Otarget -C os route-test &
run arm "$qemu" make -j5 -C os arm-test QEMU="$QEMU" &
run panel "$unicorn" $PY tools/test_panel.py &
run start "$unicorn" $PY tools/test_start.py &
run power "$unicorn" $PY tools/test_power.py &
run motion "$unicorn" $PY tools/test_motion.py &
run about "$unicorn" $PY tools/test_about.py &
run bookcover "$unicorn" $PY tools/test_bookcover.py &
run page "$unicorn" $PY tools/test_page.py &
run usbtest "$unicorn" $PY tools/test_usbtest.py &
run live "$unicorn" $PY tools/test_live.py &
run drives "$unicorn" $PY tools/test_drive.py &
run memotest "$both" $PY tools/test_memotest.py &
run shot "$unicorn" $PY tools/test_shot.py &
original=(); [ ! -r "$PARTS/original.lfi" ] || original=(--parts "$PARTS")
for i in 1 2 3 4; do run flash-$i "" python3 tools/test_flash.py --part $i/4 --rounds "${ROUNDS:-6}" --seed "$SEED" "${original[@]}" & done
run kinds "" python3 tools/test_kinds.py --seed "$SEED" "${original[@]}" &
for i in 1 2; do run startup-$i "" python3 tools/test_startup.py --part $i/2 --seed "$SEED" & done
run boot "$maker" $PY tools/test_boot.py "$ORIGINAL" "$BOOTRECORD" --rounds 8 &
run update "$maker" $PY tools/test_update.py "$ORIGINAL" "$BOOTRECORD" --seed "$SEED" &
run writer "$maker" $PY tools/test_writer.py "$ORIGINAL" "$BOOTRECORD" --seed "$SEED" --cuts 24 &
starts=(); [ ! -r "$ORIGINAL" ] || [ ! -r "$RECORD" ] || starts=("$ORIGINAL" "$RECORD" --seed "$SEED")
run net "$unicorn" $PY tools/test_net.py "${starts[@]}" &
whole=(); [ ! -r "$BOOTRECORD" ] || [ ! -r "$PARTS/original.lfi" ] || whole=(--boot "$BOOTRECORD" --parts "$PARTS")
[ ${#whole[@]} = 0 ] || [ ! -r "$RECORD" ] || whole+=(--record "$RECORD")
run mend "$unicorn" $PY tools/test_mend.py --seed "$SEED" "${whole[@]}" &
run remedy "$unicorn" $PY tools/test_remedy.py --seed "$SEED" "${whole[@]}" &
run parts "" python3 tools/test_parts.py &
run release "" python3 tools/test_release.py &
run convert "" python3 tools/test_book.py &
run send "" python3 tools/test_send.py &
run nand "$maker" $PY tools/test_nand.py os/a02os.elf "$BOOTRECORD" &
run fast "$maker" $PY tools/test_fast.py os/a02os.elf "$BOOTRECORD" "$SEED" &
run chips "$unicorn" $PY tools/test_chips.py "$SEED" &
run store "$maker" env -u PARTS $PY tools/test_store.py os/a02os.elf "$BOOTRECORD" "$SEED" &
wait
[ -e "$LOGS/summary" ] || { echo "there is no test of this name"; exit 1; }
[ ! -e "$LOGS/failed" ] && echo "all passed; output in $LOGS" || { echo "FAILED; output in $LOGS"; exit 1; }
