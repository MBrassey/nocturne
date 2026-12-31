# The tools that build and test Nocturne: Arch Linux as it was on one day. The image is named by its digest, and every package by the
# SHA-256 of its file (packages), so the same bytes come out of it wherever they are fetched from. tools/container.sh uses it, and
# pin.sh writes the list anew.
FROM archlinux:base-20261227.0.654923@sha256:2ae190ae22928877ca9c8c3b6f4843db3462597fea2c376958402e05715f731c
ARG ARCHIVE=https://archive.archlinux.org/packages/.all
COPY packages /
# The compiler brings its libraries for every kind of ARM processor, 2 GB of them. We need the one for a Cortex-M4F.
RUN printf '%s\n' '[options]' \
		'NoExtract = usr/lib/gcc/arm-none-eabi/*/arm/* usr/lib/gcc/arm-none-eabi/*/thumb/* !usr/lib/gcc/arm-none-eabi/*/thumb/v7e-m+fp/hard/*' \
		'NoExtract = usr/arm-none-eabi/lib/* usr/arm-none-eabi/include/c++/* usr/bin/arm-none-eabi-lto-dump usr/lib/gcc/*/cc1plus usr/bin/lto-dump' \
		'NoExtract = usr/share/fonts/noto/* !usr/share/fonts/noto/NotoSans-*' >> /etc/pacman.conf && \
	mkdir /new && cd /new && \
	sed "s|.* |$ARCHIVE/|" /packages | xargs curl -gfsS --retry 8 --retry-all-errors --parallel --parallel-max 6 --remote-name-all && \
	sha256sum --quiet -c /packages && \
	pacman -U --noconfirm --noprogressbar *.pkg.tar.zst >/dev/null && \
	cd / && rm -rf /new /var/cache/pacman /var/lib/pacman/sync
