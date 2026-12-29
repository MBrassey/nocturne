# Nocturne

A fast, good-looking replacement system for the **AGPTEK A02** family of small MP3 players
(Actions ATJ2157 chip, 128×160 screen), built around two things: playing music and easy Bluetooth.

![Startup, Home, Now playing and Bluetooth](docs/hero.png)

Nocturne is installed for good and starts by itself; the original system stays on the player next to it. It is made for
the A02 with Bluetooth and its firmware of July 2025. Any other player is recognised and left alone.

> **Status:** version 0.4.1 is installed on a real player and in its last tests. The newest *release* is still 0.3.0,
> which only runs from memory until the player is switched off: the steps below apply from the next release on.

## Get it

On Linux:

```sh
curl -fsSL https://raw.githubusercontent.com/MBrassey/nocturne/main/install.sh | sh
```

Then plug in the player and run:

```sh
nocturne install
```

That is also how you upgrade: it fetches the newest release first. It saves a checked copy of the original system on the
computer, writes, and compares every byte. Leave the player connected until it says it is done; if anything interrupts
it, run it again. An interrupted player has no system until then and waits for the computer.

- **Original system:** hold **M** while switching on, or choose it in the power menu. Its settings are reset once.
- **Upgrading:** an installed player is not visible over USB. Connect the cable, then choose USB recovery in the power
  menu, or hold **Play** for 6 seconds while switching on.
- **Removing it:** `nocturne restore`. **Only trying it:** `nocturne start`. **Versions:** `nocturne status`.
- If Nocturne fails to run for a minute three times in a row, the player starts the original system by itself.

The first installation downloads the maker's official update (64 MB) to prepare the maker's own USB files on your
computer. For that it needs a C compiler and a program that opens `.rar` files (`bsdtar` or `unrar`), once.

You need Python 3 and libusb (most Linux desktops have both). The installer asks for your password once, to
let you talk to the player over USB. macOS should work but has not been tried. Windows is not supported.

**microSD card:** FAT32 or exFAT, any size. Put songs in a folder called `Music`. To copy songs, use the
original system (hold M while switching on): the player then shows up on the computer as a drive.

## What it looks like

| | | |
|:-:|:-:|:-:|
| ![](docs/screens/home.png) | ![](docs/screens/btfind.png) | ![](docs/screens/btok.png) |
| **Home.** Everything is one press away | **Bluetooth.** Searches by itself and highlights what it finds | **Connected.** One press on Play |
| ![](docs/screens/folders.png) | ![](docs/screens/playing.png) | ![](docs/screens/homeplay.png) |
| **Music.** Folders with covers, songs inside | **Now playing.** A visualizer driven by the sound | **Keeps playing** while you do other things |
| ![](docs/screens/recorder.png) | ![](docs/screens/style.png) | ![](docs/screens/settings.png) |
| **Recorder.** Pause, continue, add marks | **Style.** Seven themes | **Settings** |

## Buttons

| Button | Menus | Now playing |
|---|---|---|
| **M** | up (hold: faster) | song options: shuffle, repeat, sleep timer, show in folder; louder on players without volume buttons |
| **VOL** | down (hold: faster) | quieter |
| **Next** | open (Home: right; Bluetooth device: options) | next song |
| **Previous** | back (Home: left) | start of song, then previous song |
| **Play** | open, connect | pause |
| **Back** | back | back to the list, music keeps playing |
| **Hold Back** 2 s | power menu | power menu |

**Shuffle and repeat** are two settings, in the song options and in Settings. Now playing always shows both, left of
the song's number, dim when off: straight or crossed arrows, and a loop with a × (off), plain (all) or with a 1 (one).

| | Repeat off | Repeat all | Repeat one |
|---|---|---|---|
| **Shuffle off** | to the end of the folder, then stops | the folder over and over | the same song again |
| **Shuffle on** | every song once, then stops | every song once, then again, without end | the same song again |

Next and Previous always move on, in the order that is set. Choosing a song or switching shuffle starts a new round.

If it ever freezes, it restarts within a few seconds. Should the player not react at all, even with a blank screen, hold
**Play** for 30 seconds, let go, and hold it for 3 seconds to switch on.

## Make it yours

Put your own pictures and colors on the card, in a folder called `Style`:

| File | What |
|---|---|
| `boot.bmp` | startup picture, 128×160, 24-bit |
| `wallpaper.bmp` | behind Home, 128×160, 24-bit |
| `theme.txt` | colors and name, for example `accent = #ff8800` and `title = Kitchen Pod` |

`tools/mkstyle.py` makes these from any pictures:

```sh
tools/mkstyle.py /path/to/card --boot photo.jpg --wallpaper sky.png --title "Kitchen Pod" --color accent=#ff8800
```

## Works / does not work yet

| | |
|---|---|
| Checked on a real player | permanent installation, starting, screen and buttons, a 512 GB exFAT card, more than an hour of music over Bluetooth at a time, visualizer, restart after a freeze |
| Checked in the simulator only | speaker and wired headphones over a long time, recorder, low battery, cards from 1 GB to 1.5 TB in FAT16, FAT32 and exFAT, putting the original system back |
| Missing | FLAC / AAC / OGG / Opus / WMA, the player's internal storage, FM radio, album art, video, photos, e-books, browsing by artist, copying files over USB |

Only players with the ATJ2157 chip can run it; `nocturne` checks this first and stops otherwise.
Developed on an A02 with Bluetooth (drive name `AGP-A02T`).

## Building

See [docs/DEVELOPING.md](docs/DEVELOPING.md): firmware build, the PC simulator that runs the real interface, and
how releases are made.

## Credits and license

MIT. Built on the excellent [A02-OS](https://github.com/TheWirelessPhoenix/a02-os); see [NOTICE.md](NOTICE.md).
Not affiliated with AGPTEK or Actions Semiconductor. Use at your own risk.
