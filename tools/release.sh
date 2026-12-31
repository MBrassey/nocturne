#!/bin/bash
# Releases the version in VERSION, as it is in the last commit. Three steps:
#   tools/release.sh --dry-run    builds it with the pinned tools (tools/container.sh), tests exactly that, and leaves it in dist/
#   tools/release.sh              the same, unless that was just done with this very commit, and then pushes a tag that says the checksum.
#                                 GitHub builds the tag once more, compares, and prepares a release that nobody else can see yet
#                                 (.github/workflows/release.yml)
#   tools/release.sh --publish    when that is done: compares GitHub's files with those in dist/, and makes the release public
# With the player's own firmware on this computer more is tested: ORIGINAL, BOOTRECORD, RECORD and PARTS, see tools/test.sh.
set -euo pipefail
cd "$(dirname "$0")/.."
fail() { echo "$*" >&2; exit 1; }
v=$(cat VERSION) && tag=v$v package=nocturne-$v.tar.gz

case ${1-} in
"" | --dry-run) ;;
--publish)
	tmp=$(mktemp -d) && trap 'rm -rf "$tmp"' EXIT
	gh release download "$tag" --dir "$tmp" || fail "GitHub has not prepared version $v yet: look at its Actions page."
	for f in "$package" SHA256SUMS; do cmp "dist/$f" "$tmp/$f" || fail "GitHub's $f is not the one that was tested here. Do not publish it."; done
	gh release edit "$tag" --draft=false --latest
	exit
	;;
*) sed -n '2,8s/^# *//p' "$0"; exit 2 ;;
esac

[ -z "$(git status --porcelain)" ] || fail "Commit your changes first."
[ "${1-}" = --dry-run ] || [ "$(git branch --show-current)" = main ] || fail "A release is made from the branch main, as install.sh comes from there."
grep -qx "## $v" CHANGELOG.md || fail "CHANGELOG.md has no section for $v."
! git rev-parse -q --verify "refs/tags/$tag" >/dev/null || fail "Version $v is released already: put the next number into VERSION."

# Which commit has passed all tests, and with which package. Nothing else is taken for it
passed() { echo "$(git rev-parse HEAD) $(cat dist/SHA256SUMS)"; }
if [ "${1-}" != --dry-run ] && [ -r dist/passed ] && [ "$(cat dist/passed)" = "$(passed)" ] && (cd dist && sha256sum --check --quiet SHA256SUMS); then
	echo "This commit has just passed all tests."
else
	rm -f dist/passed
	tools/pack.sh dist
	# The same files once more, for the tests: nothing that was built here before can get in between
	rm -rf dist/test && mkdir dist/test && git archive HEAD | tar -x -C dist/test
	ROUNDS=50 LOGS=logs dist/test/tools/container.sh tools/test.sh || fail "The output of the tests is in dist/test/logs."
	(cd "dist/nocturne-$v" && find os -name '*.bin') | while read -r f; do cmp "dist/nocturne-$v/$f" "dist/test/$f" || fail "This is not what was tested."; done
	tools/container.sh tools/check.sh
	tools/container.sh python3 tools/test_install.py dist
	own=() # what is the maker's stays outside of any container
	[ ! -r "${PARTS:-$HOME/.local/share/nocturne/parts}/original.lfi" ] || own+=(flash-1 kinds)
	[ ! -r "${ORIGINAL-}" ] || [ ! -r "${BOOTRECORD-}" ] || own+=(boot nand store)
	[ ! -r "${ORIGINAL-}" ] || [ ! -r "${RECORD-}" ] || own+=(net)
	[ ${#own[@]} = 0 ] || LOGS=logs/own dist/test/tools/test.sh "${own[@]}" || fail "The output of the tests is in dist/test/logs/own."
	passed >dist/passed
fi
cat dist/SHA256SUMS
[ "${1-}" != --dry-run ] || exit 0

git tag -a "$tag" -m "Nocturne $v" -m "$(cat dist/SHA256SUMS)"
git push --atomic origin main "$tag" || { git tag -d "$tag"; fail "Nothing was released. Has somebody else changed main meanwhile? Then: git pull, and once more."; }
echo "GitHub builds it once more now, which takes about ten minutes. Then: tools/release.sh --publish"
