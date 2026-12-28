# Developing

## Build

You need `arm-none-eabi-gcc`, `make`, and Python 3 with Pillow and the Noto Sans fonts for the artwork.

```sh
python3 tools/mkart.py && python3 tools/mkassets.py   # only after changing pictures, icons or fonts
make -C os all route-test
python3 tools/nocturne.py start                       # run your build on the player
```

- `assets/boot.png`, `assets/wallpaper.png`: built-in pictures. `assets/logo.png`: small logo, drawn in the theme color.
- `os/link.ld` describes the memory: about 224 KB in all, so size matters.

## Simulator

`sim/` runs the real interface, player, file system and Bluetooth driver on a PC, with memory checks on.
Only the hardware drivers are replaced.

```sh
make -C sim
ASAN_OPTIONS=detect_leaks=0 sim/sim card.img "wait:3500,next,play,wait:2000,shot:bluetooth.ppm"
sim/sim card.img put song.mp3 /Music/song.mp3
```

Keys: `next prev m down back play power volup voldn`; also `wait:MS`, `shot:FILE.ppm`, `btdrop`, `btkey:HEX`.
Use `none` instead of an image for "no card". `BTPAIRED=1`, `BTFAIL=1`, `BTDEAD=1` and `BTNOABS=1` change how the
pretend Bluetooth module behaves.

## Bluetooth module

A separate Actions ATS2851 runs the whole radio side. It hangs on UART0 at 115200 baud, power on GPIO20.
Messages are `AA len_hi len_lo op payload checksum`; `os/src/bt.c` lists the ones used. The receive DMA moves
8 bytes at a time, so the end of a message has to be read from the UART by hand (`os/src/bt_hw.c`).

## Reading a running player

`tools/player.py` reads live state and presses buttons over USB. It needs
[actions_flash](https://github.com/ilyakurdyukov/actions_flash) built in `tools/actions_flash` with
`payload_arm/adfus.bin`. Poll gently: its loader can lock up when polled quickly while Bluetooth is running.

## Permanent install

`os/boot/` is A02-OS's boot stub. It is proven on the A02 without Bluetooth only, with firmware 1.101.37, so it is
not offered here until it has been checked against the Bluetooth model's firmware and memory chip.

## Releasing

Set the version in `VERSION`, add a section to `CHANGELOG.md`, commit, then run `tools/release.sh`. It builds, tests,
tags `vX.Y.Z` and publishes the package that `nocturne` downloads. `--dry-run` stops before publishing.
Try the build on a real player first: everybody's player gets it at the next start.
