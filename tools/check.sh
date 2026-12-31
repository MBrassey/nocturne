#!/bin/bash
# Looks for mistakes without running anything:  tools/container.sh tools/check.sh [files | compile | c | python | shell | actions]...
#   files    nothing of the maker's and no key is in the repository, now or in any earlier commit (tools/check_files.py)
#   compile  firmware, tests and simulators, with all usual warnings, and each of them is an error
#   c        cppcheck reads the firmware        python, shell, actions   ruff, shellcheck and actionlint the rest
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
tmp=$(mktemp -d) && trap 'rm -rf "$tmp"' EXIT

files() { python3 tools/check_files.py && python3 tools/test_files.py; }

# In a copy, so that nothing is left over from a build before. The Makefiles alone ask for less: another compiler has other warnings
compile() {
	mkdir "$tmp/all" "$tmp/bin" && git ls-files -z --cached --others --exclude-standard os sim VERSION | xargs -0 cp --parents -t "$tmp/all" || return
	local c
	for c in cc gcc arm-none-eabi-gcc; do
		printf '#!/bin/sh\nexec %s "$@" -Wall -Wextra -Werror\n' "$(command -v $c)" >"$tmp/bin/$c" && chmod +x "$tmp/bin/$c"
	done
	PATH=$tmp/bin:$PATH make -k -j"${JOBS:-4}" -C "$tmp/all/os" all arm-test host/photo_speed.elf QEMU=true >/dev/null && # which runs nothing
		PATH=$tmp/bin:$PATH make -k -j"${JOBS:-4}" -C "$tmp/all/sim" sim art fuzz names pages photo letters >/dev/null
}

# What it takes for mistakes here, and is none. An entry that is not needed any more is reported.
known=(
	subtractPointers:os/src/app.c subtractPointers:os/boot/net.c comparePointers:os/src/crash.c # the linker says where a memory begins and ends
	syntaxError:os/boot/cold.c # it cannot read a variable that is kept in a register of its own
	bufferAccessOutOfBounds:os/src/{ape,radio}.c objectIndex:os/src/main.c # members side by side, used as one
	uninitvar:os/src/{ape,main,radio}.c uninitvar:os/src/{libtags,recapp}.h legacyUninitvar:os/src/photo_copy.h uninitvar:os/boot/usbtest.c # filled in a loop or by another name, or not used then
	arrayIndexOutOfBoundsCond:os/src/{bt,vorbis}.c arrayIndexOutOfBoundsCond:os/src/{avi,photo_menu}.h # excluded a few lines before
	constStatement:os/src/nand.c nullPointerRedundantCheck:os/lib/fatfs/ff.c
	memsetZeroBytes:os/src/jpeg_data.h # what Photos remembers of a scan, covers do without
)
c() {
	cppcheck -q -j"${JOBS:-4}" --std=gnu99 --platform=arm32-wchar_t4 --enable=warning,performance,information --error-exitcode=1 \
		--suppress=checkersReport --check-level=exhaustive "${known[@]/#/--suppress=}" -DVERSION='"1.0.0"' -Ios/src -Ios/lib/fatfs -Ios/lib/minimp3 os/src os/boot
}

python() { ruff check --isolated --no-cache --quiet --output-format concise --select F,E9,PLE,W605,B012,B015,B018 tools sim; }
shell() { shellcheck -x -P SCRIPTDIR -S warning install.sh .github/*.sh tools/*.sh tools/container/*.sh sim/*.sh; }
actions() { [ ! -d .github/workflows ] || actionlint; }

failed=0
[ $# != 0 ] || set -- files compile c python shell actions
for what; do
	begun=$SECONDS
	if $what >"$tmp/said" 2>&1; then
		echo "ok    $what, $((SECONDS - begun)) s$(sed -n 's/^ok   / -/p' "$tmp/said" | tr -d '\n')"
	else
		failed=1; echo "FAIL  $what"; head -100 "$tmp/said"
	fi
done
exit $failed
