# Shared by the test suites here. Every check gets its own copy of a card, and of the built-in storage if that can be written;
# JOBS (8) of them run at a time, and the results come out in order. ONLY=text: just the checks with that in their name.
# shellcheck shell=bash disable=SC2034 # what is not used here is used there
export ASAN_OPTIONS=detect_leaks=0
make -s sim || exit 1
D=$(mktemp -d) && trap 'rm -rf "${D:?}"' EXIT
C=card WANT='' checks=0 # the card; what the output has to hold (without it: a clean end)
one() {
	local card="$D/run.$BASHPID.img" own=$BUILTIN out ok
	cp --reflink=auto "$D/$C.img" "$card"
	[[ -z $BUILTIN_WRITE && $2 != *BUILTIN_WRITE=* || -z $BUILTIN ]] || { own=$card.own; cp --reflink=auto "$BUILTIN" "$own"; }
	out=$(env BUILTIN="$own" $2 nice ./sim "$card" "$3" 2>&1)
	ok=$?
	rm -f "$card" "$card.own"
	if [ -n "$WANT" ]; then
		grep -q -- "$WANT" <<<"$out" && ! grep -qE 'runtime error|Sanitizer' <<<"$out"
		ok=$?
	fi
	if [ $ok = 0 ]; then
		printf 'ok    %-34s %s\n' "$1" "$(grep -o '[0-9]* gaps\|[0-9]* checks\|stress:.*' <<<"$out" | tr '\n' ' ')"
	else
		printf 'FAIL  %s\n%s\n' "$1" "$(tail -8 <<<"$out")"
	fi
}
check() { # name, variables, steps
	[[ $1 == *"$ONLY"* ]] || return 0
	while (($(jobs -rp | wc -l) >= ${JOBS:-8})); do wait -n; done
	one "$@" >"$D/result.$checks" 2>&1 &
	checks=$((checks + 1))
}
steps() { for ((r = 0; r < $2; r++)); do printf '%s,wait:120,' "$1"; done; }
# Settings (rows.py): the names of all rows, SET_STYLE in shell.h is style. tile_of style: its tile; row style: its place in the
# list of that; to style: the way there from the first tile. Back leads to the tile, and once more to Home.
declare -A TILE_OF PLACE
while read -r name tile place; do ROWS+=("$name") TILE_OF[$name]=$tile PLACE[$name]=$place; done < <(python3 rows.py)
tile_of() { echo "${TILE_OF[$1]?no setting $1}"; }
row() { echo "${PLACE[$1]?no setting $1}"; }
to() { local tile; tile=$(tile_of "$1"); if [[ $tile = [a-z]* ]]; then to "$tile"; else steps next "$tile"; fi; printf 'play,wait:300,'; steps down "$(row "$1")"; }
# Where a tile of More is: entry clock, and the way there from the first one. The names are those in app.h, APP_CLOCK is clock.
mapfile -t TILES < <(grep -o 'enum { APP_[^}]*' ../os/src/app.h | grep -o 'APP_[A-Z]*' | cut -d_ -f2 | tr '[:upper:]' '[:lower:]')
entry() { for ((r = 0; r < ${#TILES[@]}; r++)); do [ "${TILES[r]}" != "$1" ] || echo $r; done; }
to_entry() { steps next "$(entry "$1")"; }
at_entry() { local r; r=$(entry "$1"); echo "expect:sel=$((r + (r > 0)))"; } # there is a gap beside the first one, which is as wide as the display
# With More highlighted on Home: the recorder in it
REC="play,wait:300,expect:screen=11,$(to_entry recorder)play"
finish() {
	wait
	for ((i = 0; i < checks; i++)); do cat "$D/result.$i"; done | tee "$D/results"
	! grep -q '^FAIL' "$D/results" && [ $checks != 0 ]
	exit
}
