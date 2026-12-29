# Developing

## Build

You need `arm-none-eabi-gcc`, `make`, a C compiler for the PC with its sanitizers, and Python 3 with Pillow and the
Noto Sans fonts for the artwork.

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

Keys: `next prev m down back play power volup voldn`; also `wait:MS`, `shot:FILE.ppm`, `btkey:HEX`,
`btdrop` (connection lost), `btaway:1` (out of reach until `btaway:0`), `btcall` (headphones connect by themselves),
`btreset`, `btmute:1` (module silent), `btloss:PERCENT` and `btnoise:PERCENT` (messages lost or damaged),
`expect:WHAT` (stops with an error unless it is so; see `expect()` in `sim.c`) and `stress:SECONDS:SEED`.
Music from the speaker that nobody asked for always stops the run with an error.
`sim/bt_test.sh` makes its own small card and runs all Bluetooth scenarios.
Use `none` instead of an image for "no card". `BTPAIRED=1`, `BTFAIL=1`, `BTDEAD=1` and `BTNOABS=1` change how the
pretend Bluetooth module behaves. Drawing, decoding and card work take
about as long as on the player; `sim/gap_test.sh` checks that the sound never runs out meanwhile.
`sim/order_test.py` checks which song follows which with every setting of shuffle and repeat. `sim/menu_test.sh` opens
every screen and chooses every entry, `sim/redraw_test.sh` compares every partial redraw with a full one, and
`sim/record_test.py` checks what survives a power cut. `sim/fuzz_test.py` plays thousands of damaged and unusual files through the player.
`sim/cut_test.py` takes the power away after every single sector written while saving and recording.
`sim/card_test.py` tries cards that refuse writing, are full, or hold odd names.
`sim/monkey_test.sh` presses random keys on cards of every kind while other things happen, and checks that the picture
on the screen is complete and the highlight in its list. `sim/screen_test.py` checks what is shown in rare moments.
The tests need `ffmpeg`, `mkfs.fat` and `mkfs.exfat`.

## Installing

`tools/flash.py` writes the player's storage with the maker's own USB loader and driver (`tools/parts.py` prepares them).
`os/boot/panel.c` draws the progress on the player in between; `tools/screen.py` sends it the pictures, which
`tools/mkinstall.py` makes. The screen shares its data wires with the storage chip, so the program hands them back as they
were. `tools/test_flash.py` interrupts an installation at every single step, `tools/test_panel.py` runs the drawing in an
emulator (needs `unicorn`), and `tools/test_install.py` plays through what a new computer does.

The startup picture is kept in the boot area, behind the player's own boot program, in two copies. `tools/bootlogo.py` changes
it after everything else is installed: only if the boot program is the known one, one copy at a time, and only while the other
has just been read back as good. `os/boot/page.c` reads the pages with the maker's driver; `tools/test_page.py` tests it.

## Bluetooth module

A separate Actions ATS2851 runs the whole radio side. It hangs on UART0 at 115200 baud, power on GPIO20.
Messages are `AA len_hi len_lo op payload checksum`; `os/src/bt.c` lists the ones used. The receive DMA moves
8 bytes at a time, so the end of a message has to be read from the UART by hand (`os/src/bt_hw.c`).
Like the original system, the player sends nothing to keep a connection alive. The second byte of each link message
is not used by the original system either; `bt_log` keeps it (kind 3), as it may tell why a connection ended.

## Reading a running player

`tools/player.py` reads live state and presses buttons over USB. It needs
[actions_flash](https://github.com/ilyakurdyukov/actions_flash) built in `tools/actions_flash` with
`payload_arm/adfus.bin`. Poll gently: its loader can lock up when polled quickly while Bluetooth is running.

## Permanent install

`os/boot/` is the boot loader. It takes the place of the original system's `KER_INIT.BIN` and starts Nocturne, the
original system or USB recovery. `tools/image.py` puts it, Nocturne and the two pictures into a copy of the player's
own firmware; the size never changes. `tools/parts.py` prepares the maker's files on the user's computer, and
`tools/flash.py` writes. Nothing of the maker's belongs in this repository or in a release.

- Two notes at the end of RAM survive a restart: `0x137ff8` asks for the original system once, `0x137ff0` counts starts
  that did not last a minute. Keep `os/link.ld`, `os/src/power.c` and `os/boot/stub.c` in step.
- Never call a function at a fixed address through a constant that the compiler can see: GCC 16 passes the constant
  on to other functions, takes the call for an error and removes the rest of the code. See `brec_read()`.
- The finishing command makes the maker's driver check the firmware, and erase the boot records if it is bad. It
  may only be sent after everything was read back identical.

- The computer sees nothing of a player that runs Nocturne from its storage: installing starts from USB recovery.
- An unfinished player is recognised by its first sector, which is written first. Only if that is unreadable are the notes
  in `~/.local/share/nocturne/player/job-*.json` used.

`tools/test_flash.py` rehearses installing with interruptions at every step. `tools/test_install.py dist` runs `install.sh`
and the `nocturne` command with every shell it finds, without internet or player. `tools/test_boot.py ORIGINAL BOOTRECORD`
runs the loader in an emulator (needs `unicorn`).

## Releasing

Set the version in `VERSION`, name the top section of `CHANGELOG.md` after it (`## X.Y.Z`), commit, then run `tools/release.sh`. It builds, tests,
tags `vX.Y.Z` and publishes the package that `nocturne` downloads. `--dry-run` stops before publishing.
Try the build on a real player first: everybody gets it with the next `nocturne install` or `nocturne start`.
