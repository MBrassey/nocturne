#!/bin/bash
# Builds Nocturne from the files of a commit alone, in an empty folder and with the pinned tools (tools/container.sh), and packs it:
#   tools/pack.sh [DIRECTORY [COMMIT]]      nocturne-X.Y.Z.tar.gz, Nocturne-X.Y.Z.nocturne and SHA256SUMS in DIRECTORY (dist), from COMMIT (HEAD)
# The first is for the computer that installs it, the second for a player that takes it over by itself (docs/dev/start.md#updates).
# The same commit gives the same bytes, whoever does it, wherever and whenever: tools/test_pack.sh, tools/reproduce.sh.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ "${1-}" != --here ]; then
	out=${1:-dist} commit=$(git rev-parse --verify "${2:-HEAD}^{commit}")
	git cat-file -e "$commit:tools/pack.sh" 2>/dev/null || { echo "This version is older than builds that can be repeated." >&2; exit 1; }
	mkdir -p "$out" && out=$(cd "$out" && pwd)
	tmp=$(mktemp -d) && trap 'rm -rf "$tmp"' EXIT
	git archive "$commit" | tar -x -C "$tmp"
	SOURCE_DATE_EPOCH=$(git log -1 --format=%ct "$commit") "$tmp/tools/container.sh" tools/pack.sh --here >&2
	(cd "$tmp/dist" && for f in *; do rm -rf "${out:?}/$f"; cp -R "$f" "$out/"; done)
	cat "$out/SHA256SUMS"
	exit
fi

# with the pinned tools, in a folder with nothing else in it
v=$(cat VERSION)
make -j"$(nproc)" -C os all
grep -qx "$v" <(strings os/a02os.bin) || { echo "the system was not built as $v" >&2; exit 1; }
rm -rf dist; d=dist/nocturne-$v; mkdir -p "$d/os/art" "$d/os/boot" "$d/os/parts" "$d/tools"
cp VERSION LICENSE NOTICE.md README.md CHANGELOG.md "$d/"
# the manual and the pictures are not in the package: there the links lead to those of the same version
sed -i -E "s#\]\((docs/[^)]*\.png)\)#](https://raw.githubusercontent.com/MBrassey/nocturne/v$v/\1)#g; s#\]\((docs/[^)]*)\)#](https://github.com/MBrassey/nocturne/blob/v$v/\1)#g" "$d"/*.md
cp os/a02os.bin os/more.bin os/side.bin "$d/os/"; cp os/parts/*.bin "$d/os/parts/"; cp os/boot/{stub,panel,page,mend,mend_write}.bin "$d/os/boot/"
cp os/art/*.art os/art/startup.pic "$d/os/art/"
cp tools/{nocturne,usb,flash,mend,tables,remedy,parts,image,screen,clock,kept,bootlogo,copies,report,book,cover,video,song,photo,things,send,stock,findmusic,places,storage,levels,mkstyle}.py tools/70-mp3-recovery.rules "$d/tools/"
cp -R os/licenses "$d/licenses"
# the sums of all files, and at the end that of the list: nothing gets onto a player if one of them does not fit (damaged() in tools/nocturne.py)
(cd "$d" && find -- * -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum) >dist/files.sum
s=$(sha256sum <dist/files.sum) && echo "$s" >>dist/files.sum && mv dist/files.sum "$d/"
# neither who packs it nor when leaves a trace: the files are as old as the commit
tar -C dist --format=ustar --sort=name --mtime="@$SOURCE_DATE_EPOCH" --mode=u=rwX,go=rX --owner=0 --group=0 --numeric-owner -cf - "nocturne-$v" |
	gzip -9n >"dist/nocturne-$v.tar.gz"
python3 tools/mkupdate.py -o "dist/Nocturne-$v.nocturne"
(cd dist && sha256sum "nocturne-$v.tar.gz" "Nocturne-$v.nocturne" >SHA256SUMS)
