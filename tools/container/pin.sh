#!/bin/bash
# Chooses the packages of the container anew, as they were on one day: tools/container/pin.sh 2026/12/28 (a day in https://archive.archlinux.org/repos)
# pacman fetches them and accepts only what Arch Linux has signed; the list keeps the sums of these files. For a newer image write
# its tag and digest into the Dockerfile first. Afterwards the system may be a few bytes larger or smaller: tools/release.sh --dry-run.
set -euo pipefail
cd "$(dirname "$0")"
day=${1:?a day, such as 2026/12/28}
want=(
	arm-none-eabi-gcc arm-none-eabi-binutils arm-none-eabi-newlib make # the player's system
	gcc git python python-pillow python-numpy noto-fonts               # the simulator; pictures and letters
	ffmpeg dosfstools exfatprogs mtools poppler                        # what the tests compare with and make cards with
	python-unicorn qemu-system-arm                                     # the player's processor
	dash busybox zsh libfaketime                                       # the installer in other shells; another day
	cppcheck ruff shellcheck actionlint                                # tools/check.sh
)
base=$(awk '$1 == "FROM" {print $2}' Dockerfile)
docker run --rm -i --name "nocturne-ci-pin-$$" "$base" bash -s >packages.new <<-END
	set -e
	echo 'Server = https://archive.archlinux.org/repos/$day/\$repo/os/\$arch' > /etc/pacman.d/mirrorlist
	sed -i 's/^ParallelDownloads.*/ParallelDownloads = 2/' /etc/pacman.conf # the archive turns away more
	n=0
	until pacman -Syyuuw --noconfirm --noprogressbar --disable-download-timeout --needed ${want[*]} >&2; do # what has arrived is kept
		[ \$((n += 1)) -lt 9 ] && sleep 5
	done
	cd /var/cache/pacman/pkg && sha256sum *.pkg.tar.zst
END
mv packages.new packages
wc -l packages
