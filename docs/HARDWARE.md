# The hardware

What is inside the AGPTEK A02 with Bluetooth and 64 GB (drive name `AGP-A02T`): for everybody who wants to know it exactly, or to do
something of their own with this player.

- [Chip and memory](#chip-and-memory) · [Storage](#storage) · [Display](#display) · [Sound](#sound) ·
  [Bluetooth and radio](#bluetooth-and-radio) · [Power and clock](#power-and-clock) · [Case, buttons, sensors](#case-buttons-sensors)
- [How it is wired](#how-it-is-wired) · [How it starts](#how-it-starts) · [Limits](#limits) ·
  [For your own programs](#for-your-own-programs)

The maker publishes no data sheet. So every line says where it comes from:

| Source | |
|---|---|
| **measured** | on a real player |
| **in use** | Nocturne works with it that way every day |
| **data sheet** | a public one, of that chip or of its closest relative; the link leads there |
| **original** | seen in how the original system works, not proven by a test yet |
| **maker** | said by the maker, in the manual of the A02(S)T with 8 and 16 GB; not checked |
| **calculated** | from other lines |
| **unknown** | nobody has measured it |

## Chip and memory

| | | Source |
|---|---|---|
| Main chip | Actions ATJ2157 | original |
| It says of itself | number `0x3051` | measured |
| Closest relative with a data sheet | [ATS2819][ats2819] | |
| Processor | [ARM Cortex-M4][m4]: Thumb-2, instructions for signals (DSP), floating point numbers of single precision | name original, instructions measured |
| Speed under Nocturne | 96, 144 or 192 MHz, [as much as the work needs](DEVELOPING.md#the-speed-of-the-processor), and with a cable 144 at least; 24 MHz, straight from the crystal, while it waits without one | measured |
| What it can do | 144 MHz with the same supply voltage, 192 MHz with the next higher one: 1.5 and 2 times as fast, without a mistake. 144 are for large photos, films and the visualizer, 192 for songs that are hard to decode | measured |
| Speed under the original system | 3 to 300 MHz, as much as the task needs | original |
| Working memory | 320 KB: 224 KB at `0x100000`, and 32 KB each at `0x158000`, `0x200000` and `0x300000` | measured |
| Speed of the memory | all four parts alike for the processor; copying 76 MB a second at 96 MHz | measured |
| Without the processor | ten channels (DMA) move data between memory, display, sound, storage, card, radio and Bluetooth: 4 KB in 28 µs | measured, number original |
| Memory as they see it | all of it, but the last two blocks at `0x10000000` and `0x18000000`; the last one takes 48 µs | measured |
| Fixed memory (ROM) | 32 KB at `0`, written by the maker for good: it starts the player and has the USB recovery | measured |
| Kept while the player is off | 16 bytes beside the clock | measured |

## Storage

| | | Source |
|---|---|---|
| Built-in | four flash memories of 16 GiB each, made by Intel (identification `89 84 64 3C A5 0C`), in one case or in several | measured |
| As a drive | 67.0 GB with FAT32 | measured |
| How it is written | in pages of 16 KB, each block from its first page on and without a gap, as pages behind a gap come back wrong; emptied in blocks of 8 MB, 2048 of them in each memory | measured |
| Errors | up to 40 wrong bits in a piece of data are corrected | measured |
| Connection | 8 data lines, the same ones as the display's | measured |
| microSD card | tried with 512 GB and exFAT. The way it is addressed allows for 2 TB | measured; limit by the SD standard |
| Connection of the card | 4 data lines. Under the original system at 24 MHz: 12 MB a second at best. Under Nocturne at 48 MHz if the card can do it: [up to 23 MB a second](dev/storage.md#the-card) were read and 22.5 written | measured; the original's speed from its program |
| Speed of the built-in storage | reading a page of 16 KB takes 1.4 ms with the processor at 96 MHz, 1.8 at 144 and 1.3 at 192: 9 to 12 MB a second. Writing one takes 4.6 to 6.9 ms | measured |
| Copying from a computer | 18 to 20 MB a second [to a card](dev/drives.md#on-a-real-player), with Nocturne. With the original system 1 MB a second to the built-in storage | measured |
| Copying to a computer | 20 MB a second from a card, 6.9 from the built-in storage, with Nocturne | measured |

## Display

| | | Source |
|---|---|---|
| Size | 128 × 160 pixels, upright; 1.8 inch | in use, maker |
| Controller | obeys the commands of a Sitronix [ST7735S][st7735]; its real name is unknown | measured |
| Colors | 65,536 in use, 262,144 possible | in use, data sheet |
| Connection | 8 data lines, 12 MB a second | measured |
| Time for a full picture | 3.7 ms by DMA, while songs are decoded; 29 ms by the processor | measured |
| Asleep | it keeps its picture | measured |
| What that saves | 15 µA instead of 0.9 mA. Nocturne uses it while the light is off | [data sheet][st7735] |
| Light | 16 steps | measured |

## Sound

| | | Source |
|---|---|---|
| Output | in the main chip, stereo, 16 or 24 bits, 8 to 96 kHz | measured |
| Of that Nocturne uses | 16 bits, up to 48 kHz; songs with more are converted. To play them as they are would take another 28 to 83 KB of the 320 KB of memory, and could hardly be heard: rounding to 16 bits adds noise at −98 dB, that of the output itself lies at −94 dB in the chip's relative | in use, [data sheet][ats2819] |
| Headphones | 3.5 mm jack; the player notices the plug | measured |
| Their power | unknown. The relative of the chip: 18 mW at 16 Ω, 94 dB between sound and noise | [data sheet][ats2819] |
| Speaker | one, with an amplifier of its own that can be switched off | measured |
| Microphone | built in, one channel | original |

## Bluetooth and radio

| | | Source |
|---|---|---|
| Bluetooth | a chip of its own, Actions [ATS2851][ats2851], with a fixed program of the maker | name original |
| Version, power | 5.3, up to 10 dBm | public page |
| Range | 10 m in the open | maker |
| What it does here | sends music, takes buttons and volume from the headphones, remembers paired devices | measured |
| Connection | commands over a line with 115,200 bits a second; the music as finished sound, as the headphones get it | measured |
| FM radio | [RDA5807FP][rda5807]: 50 to 115 MHz, stereo, RDS (names and texts of stations) | chip measured, rest data sheet |
| Tuning | 16 to 20 ms | measured |

## Power and clock

| | | Source |
|---|---|---|
| Battery | lithium, built in, 3.7 V, 420 mAh. Shops name 320 to 460 mAh for the versions of the A02; nobody has measured it | maker |
| Charging | with 5 V and 500 mA, for 2 hours | maker |
| How long it plays | music for 40 hours, with Bluetooth 10, radio 14: all with the original system. With Nocturne: unknown | maker |
| What is known of it | its voltage, and whether the cable is in | measured |
| Supplies | made by the main chip; in its relative 1.2 V for the processor and 3.1 V for what is around it | [data sheet][ats2819] |
| Switching on | by holding Play for about 3 seconds | measured |
| Also | by the alarm of the clock | original |
| While it is off | only the clock goes on; the working memory is empty afterwards | measured |
| With the cable in | it cannot go off, only look like it: the cable keeps the chip powered | measured |
| Clock | date and time, exact to the second; goes on while the player is off | measured |
| Watchdog | restarts a player that gives no sign of life for 5 seconds | measured |

## Case, buttons, sensors

| | | Source |
|---|---|---|
| Case | 90 × 39 × 8 mm, 30 g | maker |
| Buttons | eight: M, VOL, Previous, Next, Back and Play, and − and + for the volume | measured |
| How they are read | the first five share one line, so only one of them counts at a time. Play, − and + have lines of their own | measured |
| Way out | Play held for 30 seconds restarts a dead player, but only without the cable: with it in, nothing happens | measured |
| Other versions of the A02 | have no buttons for the volume, or a slide switch as well | original |
| USB | 2.0 with 480 Mbit/s. The player is always the device, never the computer; whether the chip could do more is unknown | measured |
| USB controller | by its registers a Faraday FOTG210 with a DMA channel for each FIFO; [what no description says](dev/usb.md#what-no-description-says) | public driver, traps measured |
| Numbers on USB | `10d6:10d6` in USB recovery, `10d6:1101` as a drive of the original system. Nocturne has the same, and is a drive when somebody [chooses that](dev/drives.md) | measured |
| Motion sensor | chip number `0x13`, so of the family MiraMEMS [DA213, DA217, DA226, DA280][da280]: 14 bits for each of three directions (two in the DA226), up to 1,000 times a second. Lying still it feels 1.05 g with a noise of 0.006 g, and gives 499 values a second when 500 are asked for. [How Nocturne uses it](dev/steps.md#the-sensor) | number and values measured, the rest from the public driver and the data sheet of the DA213B |
| Other sensors | the original system uses none for light, touch or position | original |
| Not inside | Wi-Fi, mobile network, camera, touch screen | |

## How it is wired

The pins (GPIO) as the drivers in [`os/src`](../os/src) use them. The registers are in [`hw.h`](../os/src/hw.h).

| Part | Pins | Driver |
|---|---|---|
| Display and built-in storage: data 0 to 7 | 0 to 7 | `lcd.c`, `nand.c` |
| Display: command or data, read, write, select | 8, 10, 11, 43 | `lcd.c` |
| Display: reset; light (PWM) | 21; 22 | `lcd.c` |
| Card: clock, command, data 0 to 3 | 30, 32, 33, 29, 28, 27 | `sd.c` |
| Bluetooth: UART0, power, wake-up | 38 and 39, 20, 31 | `bt_hw.c` |
| Radio, motion sensor: clock, data (I²C) | 24, 25 | `wires.c` |
| Amplifier of the speaker | 23, high = on | `guard.c` |
| Volume buttons: −, + | 55, 56, high at rest, low while pressed | `keys.c` |

On the I²C wires the radio has the address `0x10`, the motion sensor `0x27`.

Five buttons and the headphone jack share one analog input, the lower 10 bits of `0xc0010064`:

| It reads | |
|---|---|
| up to 49 | Next |
| 50 to 255 | Previous |
| 256 to 335 | M |
| 336 to 511 | VOL |
| 512 to 623 | Back |
| 640 to 783 | no button, headphones in the jack |
| 784 and more | no button, nothing in the jack |

Play is bit 1 of `0xc001002c`.

## How it starts

1. The fixed program in the chip reads the first 1 KB from the built-in storage. If that is not valid, or if it was asked to, it waits for
   a computer instead: that is USB recovery. It cannot get lost, as it is part of the chip.
2. That first KB loads the maker's boot program (88 KB), which switches on the storage, shows the startup picture and looks for the
   system.
3. The system is an image of 27 MB, kept twice. In it lie the original system and, next to it, Nocturne.
4. Nocturne's [boot loader](dev/start.md#boot-loader) decides which of the two starts.

All this was measured.

## Limits

| Limit | Why |
|---|---|
| No streaming, no updates over the air | there is no way to the internet inside, and the Bluetooth chip only does sound |
| No USB sticks, no keyboards | the player is always the device at the cable |
| Six lines of a list at a time | 128 × 160 pixels |
| Covers are made small, once, and kept | 320 KB of memory for everything; one picture from inside a song often needs more |
| Not every song in every quality | the processor has to decode it in time, see [the numbers](dev/decoders.md#speed) |
| Bluetooth sounds as it does | its chip packs the sound itself, and its program cannot be changed from here |
| The storage waits for the display | both use the same data lines, so never at the same moment |
| Switching off with the cable in only makes it dark | the cable keeps the chip powered |

## For your own programs

`tools/player.py` reads and writes the memory of a player in USB recovery, and starts programs in it, without changing what is stored.
While Nocturne runs, it reads memory and presses buttons: see [Developing](DEVELOPING.md#on-a-real-player). A mistake there ends with
pulling the cable out and holding Play for 30 seconds.

What Nocturne found out the hard way:

- **Never sleep with `wfi`.** The player froze, and neither the watchdog nor USB could wake it: only pulling the cable out and holding
  Play. *(measured)*
- **Never change the clock of the processor while the USB controller is on.** The player hangs until the cable is out. *(measured)*
- **Leave `0xc0020000` to `0xc002003c` alone.** These are fuses; what is burnt there stays. *(original)*
- **Registers that stay powered while the player is off** (the power unit from `0xc0010020` on, the wake-up pin `0xc01c0304`, the clock
  from `0xc0030000` on) lose a write that comes within two processor steps after another one. *(measured)*
- **USB recovery only sends memory.** Of any other address, such as that of a register, it drops the upper bits and sends what lies in the
  main memory there, as if all were well. *(measured)*
- **The first 8 KB at `0x100000`** belong to the ROM's USB recovery. Who keeps them free can jump there without a restart.
- **DMA** sees the last two blocks of memory [at other addresses](#chip-and-memory). Nocturne uses it with the 224 KB at `0x100000` only.
- **The display** takes pixels from DMA two at a time, and without any brake from the processor, which has to slow itself down for that.
  *(measured)*

[ats2819]: https://edit.wpgdadawant.com/uploads/news_file/program/2019/30442/tech_files/ATS2819_Datasheet_V1.9.pdf
[m4]: https://www.arm.com/products/silicon-ip-cpu/cortex-m/cortex-m4
[st7735]: https://cdn.sparkfun.com/assets/9/0/2/5/8/ST7735S_v1.1.pdf
[ats2851]: https://oemdrivers.com/actions-ats2851
[rda5807]: https://atta.szlcsc.com/upload/public/pdf/source/20180224/C77689_15194370344091364066.pdf
[da280]: https://github.com/torvalds/linux/blob/master/drivers/iio/accel/da280.c
