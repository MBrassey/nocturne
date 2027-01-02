#!/bin/bash
# Looks for mistakes without running anything:  tools/container.sh tools/check.sh [files | links | texts | compile | c | python | shell | actions]...
#   files    nothing of the maker's and no key is in the repository, now or in any earlier commit (tools/check_files.py)
#   links    every link in the texts leads to a file and a heading that are there (tools/check_links.py)
#   texts    every text on the screen is in all lists of lang/, with a translation that has room in its place (tools/mklang.py)
#   compile  firmware, tests and simulators, with all usual warnings, and each of them is an error
#   c        cppcheck reads the firmware        python, shell, actions   ruff, shellcheck and actionlint the rest
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
tmp=$(mktemp -d) && trap 'rm -rf "$tmp"' EXIT

files() { python3 tools/check_files.py && python3 tools/test_files.py; }
links() { python3 tools/check_links.py && python3 tools/test_links.py; }

# In a copy, so that nothing is left over from a build before
copy() { mkdir "$tmp/$1" && git ls-files -z --cached --others --exclude-standard "${@:2}" | xargs -0 cp --parents -t "$tmp/$1"; }

texts() { copy lists os sim tools lang VERSION && python3 "$tmp/lists/tools/mklang.py" --check; }

# The Makefiles alone ask for less: another compiler has other warnings
compile() {
	mkdir "$tmp/bin" && copy all os sim tools lang VERSION || return
	local c
	for c in cc gcc arm-none-eabi-gcc; do
		printf '#!/bin/sh\nexec %s "$@" -Wall -Wextra -Werror\n' "$(command -v $c)" >"$tmp/bin/$c" && chmod +x "$tmp/bin/$c"
	done
	PATH=$tmp/bin:$PATH make -k -j"${JOBS:-4}" -C "$tmp/all/os" all arm-test host/photo_speed.elf host/epub_speed.elf QEMU=true >/dev/null && # which runs nothing
		PATH=$tmp/bin:$PATH make -k -j"${JOBS:-4}" -C "$tmp/all/sim" sim art fuzz names pages photo epub letters encoder filter voices volume claim >/dev/null
}

# What it takes for mistakes here, and is none. An entry that is not needed any more is reported.
known=(
	subtractPointers:os/src/{app,load}.c subtractPointers:os/boot/net.c comparePointers:os/src/crash.c # the linker says where a memory begins and ends
	syntaxError:os/boot/cold.c # it cannot read a variable that is kept in a register of its own
	bufferAccessOutOfBounds:os/src/{ape,radio}.c objectIndex:os/src/shell/highlight.c # members side by side, used as one
	uninitvar:os/src/{ape,load,radio,radioapp}.c uninitvar:os/src/shell/home.c uninitvar:os/src/{libtags,recapp}.h legacyUninitvar:os/src/photo_copy.h uninitvar:os/boot/usbtest.c # filled in a loop or by another name, or not used then
	arrayIndexOutOfBoundsCond:os/src/{bt,vorbis}.c arrayIndexOutOfBoundsCond:os/src/{avi,photo_menu}.h # excluded a few lines before
	constStatement:os/src/nand.c nullPointerRedundantCheck:os/lib/fatfs/ff.c
	memsetZeroBytes:os/src/jpeg_data.h # what Photos remembers of a scan, covers do without
)
c() {
	cppcheck -q -j"${JOBS:-4}" --std=gnu99 --platform=arm32-wchar_t4 --enable=warning,performance,information --error-exitcode=1 \
		--suppress=checkersReport --check-level=exhaustive "${known[@]/#/--suppress=}" -DVERSION='"1.0.0"' -Ios/src -Ios/lib/fatfs -Ios/lib/minimp3 os/src os/boot
}

# What the package takes along (tools/pack.sh) runs on other computers. Some of them have Python 3.8
python() {
	local look="ruff check --isolated --no-cache --quiet --output-format concise" packed
	packed=$(sed -n 's#^cp tools/{\(.*\)}[.]py .*#\1#p' tools/pack.sh)
	$look --select F,E9,PLE,W605,B012,B015,B018 tools sim && once tools/*.py sim/*.py &&
		printf 'tools/%s.py\n' ${packed//,/ } | xargs $look --target-version py38 --select E9
}

# A table with the name of an earlier one in the same file takes its place, also for what stands between the two. So it happens when two branches meet, and ruff
# says nothing
once() {
	python3 - "$@" <<-"END"
	import ast, sys
	again = 0
	for path in sys.argv[1:]:
	    first = {}
	    for it in ast.parse(open(path, encoding="utf-8").read()).body:
	        made = isinstance(it, (ast.FunctionDef, ast.ClassDef))
	        names = [it.name] if made else [n.id for to in getattr(it, "targets", []) for n in ast.walk(to) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)]
	        for name in names:
	            if name in first and (made or name.isupper()):
	                print(f"{path}:{it.lineno}: {name} is there already, in line {first[name]}")
	                again += 1
	            first.setdefault(name, it.lineno)
	sys.exit(again > 0)
	END
}
shell() { shellcheck -x -P SCRIPTDIR -S warning install.sh .github/*.sh tools/*.sh tools/container/*.sh sim/*.sh; }
actions() { [ ! -d .github/workflows ] || actionlint; }

failed=0
[ $# != 0 ] || set -- files links texts compile c python shell actions
for what; do
	begun=$SECONDS
	if $what >"$tmp/said" 2>&1; then
		echo "ok    $what, $((SECONDS - begun)) s$(sed -n 's/^ok   / -/p' "$tmp/said" | tr -d '\n')"
	else
		failed=1; echo "FAIL  $what"; head -100 "$tmp/said"
	fi
done
exit $failed
