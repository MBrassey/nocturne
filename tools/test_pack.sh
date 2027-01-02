#!/bin/bash
# Two builds of the same commit have to be the same bytes, although the second is made in another folder, by another user, on another day
# and with one processor, and that computer has another language, time zone and habit of whom files are for: tools/test_pack.sh [COMMIT]
set -euo pipefail
cd "$(dirname "$0")/.."
commit=$(git rev-parse --verify "${1:-HEAD}^{commit}")
tmp=$(mktemp -d) && trap 'rm -rf "$tmp"' EXIT
tools/pack.sh "$tmp/one" "$commit" >/dev/null 2>"$tmp/log" || { cat "$tmp/log" >&2; exit 1; }
mkdir "$tmp/two"
git archive "$commit" | docker run --rm -i --name "nocturne-ci-two-$$" --network none --user 4242:4343 --cpuset-cpus 0 -e SOURCE_DATE_EPOCH="$(git log -1 --format=%ct "$commit")" \
	"$(tools/container.sh --name)" bash -euc '
		umask 077
		mkdir -p /tmp/names /tmp/somewhere/else && cd /tmp/somewhere/else && tar -x
		localedef -i en_US -f UTF-8 /tmp/names/en_US.UTF-8
		export LOCPATH=/tmp/names LC_ALL=en_US.UTF-8 TZ=Asia/Kathmandu HOME=/tmp/names USER=somebody
		echo "the second one: $(faketime "2031-02-03 04:05:06" date), uid $(id -u), $(nproc) processor, in $PWD" >&2
		faketime "2031-02-03 04:05:06" tools/pack.sh --here >&2
		tar -C dist -c .' 2>"$tmp/log" | tar -x -C "$tmp/two" || { cat "$tmp/log" >&2; exit 1; }
grep "the second one" "$tmp/log"
diff -r "$tmp/one" "$tmp/two" || { echo "FAIL  two builds of ${commit:0:9} differ"; exit 1; }
echo "ok    two builds of ${commit:0:9} are the same: $(cd "$tmp/one" && find nocturne-*/ -type f | wc -l) files, the package $(head -c16 "$tmp/one/SHA256SUMS")..., and the file for the player"
