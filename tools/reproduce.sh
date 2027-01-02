#!/bin/bash
# Builds Nocturne once more, with the pinned tools and from the public files alone, and compares every file. Needs docker and git.
#   tools/reproduce.sh 1.0.0                             with the release of that version, which is downloaded
#   tools/reproduce.sh nocturne-1.0.0.tar.gz [COMMIT]    with a package on this computer, made from COMMIT (v1.0.0)
#   tools/reproduce.sh                                   with what lies in os/ here, from the files as they are now
set -euo pipefail
from=$PWD
cd "$(dirname "$0")/.."
fail() { printf '%s\n' "$@" >&2; exit 2; }
tmp=$(mktemp -d) && trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/theirs"
case ${1-} in
"")
	commit=$(git stash create) commit=${commit:-HEAD} # with what is not committed yet; that changes nothing here
	v=$(cat VERSION) name=here
	[ -e os/a02os.bin ] || fail "Nothing has been built here: make -C os all"
	mkdir -p "$tmp/theirs/nocturne-$v"
	find os -name '*.bin' ! -path 'os/build/*' -print0 | xargs -0 cp --parents -t "$tmp/theirs/nocturne-$v"
	;;
-*) sed -n '2,5s/^# *//p' "$0"; exit 2 ;;
*)
	case $1 in
	*.tar.gz) package=$(cd "$from" && realpath "$1") v=${1##*nocturne-} v=${v%.tar.gz} ;;
	*)
		v=${1#v} package=$tmp/nocturne-$v.tar.gz base=${NOCTURNE_BASE:-https://github.com/MBrassey/nocturne/releases/download/v${1#v}}
		curl -fsSL "$base/nocturne-$v.tar.gz" -o "$package" || fail "Version $v could not be downloaded."
		curl -fsSL "$base/Nocturne-$v.nocturne" -o "$tmp/Nocturne-$v.nocturne" 2>/dev/null || true # older ones have none
		;;
	esac
	commit=${2:-refs/tags/v$v} name="nocturne-$v.tar.gz"
	git rev-parse -q --verify "$commit^{commit}" >/dev/null || fail "The files of version $v are not here. Get them first: git fetch --tags"
	tar -xzf "$package" -C "$tmp/theirs"
	;;
esac
echo "Building $([ "$name" = here ] && echo "the files that are here" || git describe --always --tags "$commit") once more..."
tools/pack.sh "$tmp/ours" "$commit" >/dev/null 2>"$tmp/log" || { tail -30 "$tmp/log" >&2; fail "It could not be built."; }

same=0 other=0
while IFS= read -r f; do
	a=$tmp/theirs/$f b=$tmp/ours/$f
	if cmp -s "$a" "$b"; then
		same=$((same + 1)); [ -z "${VERBOSE-}" ] || echo "same       $(sha256sum <"$a" | cut -c1-64)  ${f#*/}"
	else
		other=$((other + 1)); echo "DIFFERENT  ${f#*/}$([ -e "$a" ] || echo " (not in $name)")$([ -e "$b" ] || echo " (does not belong there)")"
	fi
done < <(cd "$tmp/ours" && if [ "$name" = here ]; then find nocturne-*/os -name '*.bin'; else find nocturne-*/ -type f; cd ../theirs; find nocturne-*/ -type f; fi | sort -u)
# the file with which a player takes over this version by itself, beside the package
player=Nocturne-$v.nocturne
if [ "$name" != here ] && [ -e "$tmp/ours/$player" ]; then
	if [ ! -e "${package%/*}/$player" ]; then
		echo "$player is not there, so it was not compared."
	elif cmp -s "${package%/*}/$player" "$tmp/ours/$player"; then
		same=$((same + 1))
	else
		other=$((other + 1)); echo "DIFFERENT  $player"
	fi
fi
[ $other = 0 ] || { echo "$other of $((same + other)) files are different."; exit 1; }
echo "All $same files are the same."
[ "$name" = here ] || if cmp -s "$package" "$tmp/ours/nocturne-$v.tar.gz"; then echo "So is the package, bit by bit: $(sha256sum <"$package" | cut -c1-64)"; else echo "Only the package around them was made in another way."; fi
