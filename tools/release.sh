#!/bin/sh
# Build, test, tag and publish the version in VERSION. Usage: tools/release.sh [--dry-run]
set -eu
cd "$(dirname "$0")/.."
v=$(cat VERSION); tag=v$v
grep -qx "## $v" CHANGELOG.md || { echo "CHANGELOG.md has no section for $v" >&2; exit 1; }
make -C os all route-test >/dev/null
python3 tools/test_flash.py --rounds 50 >/dev/null || { echo "the installation rehearsal failed" >&2; exit 1; }
make -C sim >/dev/null
strings os/a02os.bin | grep -qx "$v" || { echo "the system was not built as $v" >&2; exit 1; }
rm -rf dist; d=dist/nocturne-$v; mkdir -p "$d/os/art" "$d/os/boot" "$d/tools"
cp VERSION LICENSE NOTICE.md README.md CHANGELOG.md "$d/"
cp os/a02os.bin "$d/os/"; cp os/boot/stub.bin os/boot/panel.bin os/boot/page.bin "$d/os/boot/"; cp os/art/*.art os/art/startup.pic "$d/os/art/"
cp tools/nocturne.py tools/usb.py tools/flash.py tools/parts.py tools/image.py tools/screen.py tools/bootlogo.py tools/70-mp3-recovery.rules tools/mkstyle.py "$d/tools/"
cp -r os/licenses "$d/licenses"
tar -C dist --sort=name --owner=0 --group=0 --numeric-owner -czf "dist/nocturne-$v.tar.gz" "nocturne-$v"
(cd dist && sha256sum "nocturne-$v.tar.gz" > SHA256SUMS && cat SHA256SUMS)
python3 tools/test_install.py dist >/dev/null || { echo "the installer test failed" >&2; exit 1; }
[ "${1:-}" = --dry-run ] && exit 0
[ -z "$(git status --porcelain)" ] || { echo "commit your changes first" >&2; exit 1; }
git tag -a "$tag" -m "Nocturne $v"
git push origin HEAD "$tag"
awk -v v="## $v" '$0 == v {p = 1; next} /^## / {p = 0} p' CHANGELOG.md |
	gh release create "$tag" "dist/nocturne-$v.tar.gz" dist/SHA256SUMS --title "Nocturne $v" --notes-file - --verify-tag
