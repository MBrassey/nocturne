# Starting and switching off

- [From the button to the system](#from-the-button-to-the-system) · [Boot loader](#boot-loader) · [The firmware image](#the-firmware-image) ·
  [Switching off](#switching-off) · [USB recovery](#usb-recovery)
- [The startup picture](#the-startup-picture) · [Tests](#tests)
- How all this gets onto the player: [the installer](installer.md). What helps if even the player's boot program does not come to its end:
  [the safety net](net.md), which is still being tried

## From the button to the system

| | | |
|---|---|---|
| 1 | The chip's own program (ROM) | looks for a boot program in the flash. Without a good one it waits for a computer: USB recovery |
| 2 | The player's boot program | switches the display on with the startup picture, starts the storage, loads the first files of the firmware image. The installer never writes it, but for the picture |
| 3 | `os/boot/stub.c`, in the place of the original `KER_INIT.BIN` | decides what is started |
| 4 | `start.s`, then `start()` in `main.c` | Nocturne: stack, parts of the system, variables; then storages, settings, the first picture |

## Boot loader

`stub.c` looks at the buttons before anything else, so the way out never depends on Nocturne:

| | |
|---|---|
| M, VOL, Next, Previous or Back held | the original system, as if this loader had never run |
| Play held for 6 seconds more | USB recovery |
| "Original system" was chosen | the original system, once |
| three starts in a row that did not last a minute | the original system |
| anything unexpected: a wrong checksum, another boot program, a read that fails three times | the original system |
| else | loads the three parts of Nocturne and the startup picture, checks their sums, and starts it |

Two notes at the end of the memory survive a restart: `0x137ff8` asks for the original system once, `0x137ff0` counts the starts. The
count goes back to 0 after a minute, and when somebody switches the player off. Keep `os/link.ld`, `os/src/power.c` and `os/boot/stub.c`
in step.

The firmware image is in the storage twice. The boot program checks the first copy in every start and makes it anew if a sum is wrong. A page
that can no longer be read after that comes from the second copy, with one trap: the first time, the boot program's function tells the
original system about it, through a pointer that only that system sets. So the loader says that this has been done (`LAST_BLOCK`), and
`nand_system()` does the same later.

The storage controller does not reach the memory of all parts, and the boot program still runs where others belong. So each part waits
elsewhere until its place is free. `tools/test_boot.py` watches that nothing is overwritten too early.

## The firmware image

`tools/image.py` makes it from the original system in the maker's update, whatever system is on the player. The original system stays inside
and goes on working. Added are:

| | |
|---|---|
| `KER_INIT.BIN` | the boot loader, with the original file inside it |
| `A02OS.BIN`, `NOCMORE.BIN`, `NOCSIDE.BIN` | the system in three parts |
| `NOCBOOT.ART`, `NOCWALL.ART` | the built-in pictures |
| `NOC*.COD`, `NOC*.APP` | decoders and programs, [read when they are needed](../DEVELOPING.md#parts-read-when-needed) |

The player refuses an image of another size than it was given at the factory. So the room, 6 MB, is taken from the pictures and the voice of
a dictionary that no menu of the original system offers. For players that expect [another size](installer.md#the-size-of-the-system) it is made
in that one. Anything unexpected in the original stops the build.

## Switching off

`power_off()` follows the original system step by step. Bluetooth goes off first: its module would feed the player through the data pins.
With the cable in, the hardware cannot go off. Then the player stays dark and charges until Play is pressed or the cable is pulled out. If it
is still on after the last step, as the cable has gone in meanwhile, all begins anew: half a second after the cable is out, and every ten
seconds without one.

The registers that stay powered while the player is off (the power unit from `0xc0010020` on, the wake-up pin `0xc01c0304`, the clock from
`0xc0030000` on) lose a write that comes within two processor steps after another one. Measured: with none or one step in between it is lost
every time, with two never. Always use `lasting()`, which waits a millisecond, and `rtc_keep()` after the clock's. Otherwise the player goes
off without knowing what may wake it. Then only the chip's own reset starts it again: Play held for more than 8 seconds.

**When nothing works any more:** `wdt_poll()` runs in every wait and restarts the player when Back is held for 8 seconds. If even that does
not run, the watchdog does it. `crash.c` keeps a health record of this run and the one before in memory that survives a restart, and in the
settings file.

## USB recovery

It is a routine in the chip's ROM, and waits forever. `recovery.c` calls it directly, so the picture stays on the screen, with a timer
beside it: if no computer answers, or the cable is pulled out, the player restarts. A computer can also
[send the running player there](usb.md#while-nocturne-runs).

The ROM carries out commands inside its USB interrupt. A program sent by the computer starts right after the command that asks for it, with
an interrupt table of its own, and would hang at the first tick. So `recovery.c` stops the timer in that same interrupt. Until then the timer
runs, while `nocturne start` sends the new system to where this one is: what it calls lies in the second part (`os/link.ld`), which nothing
sent over USB reaches.

## The startup picture

The very first picture lies in the boot area, behind the player's own boot program, in two copies. `tools/bootlogo.py` changes it last: only if the
boot program is exactly the known one, and one copy at a time, while the other has just been read back as good. If the picture is all that
is missing, the system is complete, and running the command again finishes it.

As soon as the system runs, it shows the same picture again, in the theme that is chosen: before its first picture it reads the theme from
the clock's registers (`kept_theme()`). A player without a choice, or with colors of its listener, begins in teal. The maker's program can
show only one picture: that is in the theme that was chosen at the last installation (`kept.chosen()`). `nocturne install` writes it anew
if another one is chosen now, also when the version is the same.

| | |
|---|---|
| `assets/boot.png` | the picture that is painted |
| `os/art/startup.pic` | what `tools/mkart.py` makes of it for the boot area: 128 × 160 numbers of a byte, and what they mean in each theme (`struct startup` in `startup.h`) |
| `os/art/boot.art`, `boot.pal` | the same for the system: only the colors that the picture has, those of three themes in the first file, of six in the second. Both are only in memory while it starts |
| `bootlogo.picture(theme)` | the plain picture out of that file, in one theme |
| `os/art/install.art` | the words and numbers of the installation, without colors (`tools/mkinstall.py`). `tools/screen.py` puts them under the startup picture, both in the player's theme |

## Tests

| | |
|---|---|
| `boot` | the boot loader, with the player's own firmware and boot program, in an emulator |
| `start` | the first lines of the system, and USB recovery while the system is replaced |
| `power` | switching off, with a model of the power unit: nothing may wake the player again or leave it half on |
| `arm` | USB recovery on an emulated Cortex-M4 |

The installer has [tests of its own](installer.md#tests).
