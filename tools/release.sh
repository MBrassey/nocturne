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
v=$(cat VERSION) && tag=v$v files=("nocturne-$v.tar.gz" "Nocturne-$v.nocturne" SHA256SUMS)

case ${1-} in
"" | --dry-run) ;;
--publish)
	tmp=$(mktemp -d) && trap 'rm -rf "$tmp"' EXIT
	gh release download "$tag" --dir "$tmp" || fail "GitHub has not prepared version $v yet: look at its Actions page."
	for f in "${files[@]}"; do cmp "dist/$f" "$tmp/$f" || fail "GitHub's $f is not the one that was tested here. Do not publish it."; done
	gh release edit "$tag" --draft=false --latest
	exit
	;;
*) sed -n '2,8s/^# *//p' "$0"; exit 2 ;;
esac

[ -z "$(git status --porcelain)" ] || fail "Commit your changes first."
[ "${1-}" = --dry-run ] || [ "$(git branch --show-current)" = main ] || fail "A release is made from the branch main, as install.sh comes from there."
grep -qx "## $v" CHANGELOG.md || fail "CHANGELOG.md has no section for $v."
[ "$(head -1 os/news.txt)" = "$v" ] || fail "os/news.txt has to begin with $v. Up to three short lines follow: what is new, as the player says it before it takes this version."
! git rev-parse -q --verify "refs/tags/$tag" >/dev/null || fail "Version $v is released already: put the next number into VERSION."

# Has GitHub tested this very commit (.github/workflows/test.yml), and packed the same files? It does so on twenty computers at a time. Three times, each with
# other random numbers and at least 24 installations with random trouble, is more than what is done here, and only what is the maker's is left then. A run that
# was started again had failed in part: what fails only now and then is a mistake, too, so it does not count
tested_there() {
	local run tmp seed rounds seeds=()
	for run in $(gh run list --workflow test.yml --commit "$(git rev-parse HEAD)" --status success --limit 50 --json databaseId,attempt --jq '.[] | select(.attempt == 1).databaseId' 2>/dev/null); do
		tmp=$(mktemp -d)
		if gh run download "$run" --name nocturne --dir "$tmp" 2>/dev/null && cmp -s "$tmp/SHA256SUMS" dist/SHA256SUMS && read -r seed rounds <"$tmp/how" && [ "$rounds" -ge 24 ]; then
			seeds+=("$seed")
		fi
		rm -rf "$tmp"
	done
	[ "$(printf '%s\n' "${seeds[@]}" | sort -u | grep -c .)" -ge 3 ] || { echo "GitHub has not tested this commit three times, so all of it is tested here."; return 1; }
	echo "GitHub has tested this commit and these files, with the numbers ${seeds[*]}."
}

# The tests take a lot from the environment: which of them are wanted, how many of each, with what card. Whatever is left over there from other work, these get
# only what says where something is, and how many may run at a time
plain() {
	local v set=()
	for v in PATH HOME USER LANG TMPDIR PYTHON QEMU CPUS JOBS TESTS ORIGINAL BOOTRECORD RECORD PARTS XDG_RUNTIME_DIR ${!DOCKER_@}; do [ -z "${!v-}" ] || set+=("$v=${!v}"); done
	env -i "${set[@]}" "$@"
}

# What needs the maker's files stays outside of any container, and GitHub has never tested it: these tests, if these files are here
theirs=() own=()
with() {
	local file t
	for t in $1; do theirs+=("$t"); done
	for file in "${@:2}"; do [ -r "$file" ] || return 0; done
	for t in $1; do own+=("$t"); done
}
with "flash kinds" "${PARTS:-$HOME/.local/share/nocturne/parts}/original.lfi"
with "boot update writer nand fast store mend remedy" "${ORIGINAL-}" "${BOOTRECORD-}"
with "net" "${ORIGINAL-}" "${RECORD-}"

# Which commit has passed all tests, and with which package. Nothing else is taken for it, nor what was tested without files that are here now
passed() { echo "$(git rev-parse HEAD) $(cat dist/SHA256SUMS)"; }
has_passed() {
	local t
	[ -r dist/passed ] && [ "$(grep -v '^with ' dist/passed)" = "$(passed)" ] || return 1
	for t in "${own[@]}"; do grep -qx "with $t" dist/passed || return 1; done
	(cd dist && sha256sum --check --quiet SHA256SUMS)
}
if [ "${1-}" != --dry-run ] && has_passed; then
	echo "This commit has just passed all tests."
else
	rm -f dist/passed
	tools/pack.sh dist
	# The same files once more, for the tests: nothing that was built here before can get in between
	rm -rf dist/test && mkdir dist/test && git archive HEAD | tar -x -C dist/test
	rounds=50 suites=()
	! tested_there || rounds=0 suites=(parts host)
	plain ROUNDS=$rounds LOGS=logs dist/test/tools/container.sh tools/test.sh "${suites[@]}" || fail "The output of the tests is in dist/test/logs."
	(cd "dist/nocturne-$v" && find os -name '*.bin') | while read -r f; do cmp "dist/nocturne-$v/$f" "dist/test/$f" || fail "This is not what was tested."; done
	dist/test/tools/container.sh python3 tools/mkupdate.py -o tested.nocturne >/dev/null
	cmp "dist/Nocturne-$v.nocturne" dist/test/tested.nocturne || fail "The file for the player is not what was tested."
	plain tools/container.sh tools/check.sh
	plain tools/container.sh python3 tools/test_install.py dist
	if [ ${#own[@]} != 0 ]; then
		plain LOGS=logs/own dist/test/tools/test.sh "${own[@]}" || fail "The output of the tests is in dist/test/logs/own."
		! grep '^skip' dist/test/logs/own/summary || fail "The maker's files are here, so that has to be tested, too."
	fi
	{ passed; printf 'with %s\n' "${own[@]}"; } >dist/passed
fi
without=()
for t in "${theirs[@]}"; do grep -qx "with $t" dist/passed || without+=("$t"); done
[ ${#without[@]} = 0 ] || echo "Not tested, as files of the maker's are missing (see the top of tools/test.sh): ${without[*]}"
cat dist/SHA256SUMS
[ "${1-}" != --dry-run ] || exit 0

git tag -a "$tag" -m "Nocturne $v" -m "$(cat dist/SHA256SUMS)"
git push --atomic origin main "$tag" || { git tag -d "$tag"; fail "Nothing was released. Has somebody else changed main meanwhile? Then: git pull, and once more."; }
echo "GitHub builds it once more now, which takes about ten minutes. Then: tools/release.sh --publish"
