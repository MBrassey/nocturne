# Nocturne

A fast, good-looking replacement system for the **AGPTEK A02** family of small MP3 players
(Actions ATJ2157 chip, 128×160 screen), built around two things: playing music and easy Bluetooth.

![Startup, Home, Now playing and Bluetooth](docs/hero.png)

> **Status: early, and not a permanent install yet.** Nocturne is started over USB and runs from the player's
> memory. Switching the player off brings back the original system, and you start Nocturne again from the computer.
> The upside: it never writes to the player's own storage, so the original system stays untouched.

## Get it

On Linux:

```sh
curl -fsSL https://raw.githubusercontent.com/MBrassey/nocturne/main/install.sh | sh
```

Then plug in the player and run:

```sh
nocturne start
```

That is also how you upgrade: `nocturne start` fetches the newest release first. `nocturne update` only
fetches it, and `nocturne status` shows what you have.

You need Python 3 and libusb (most Linux desktops have both). The installer asks for your password once, to
let you talk to the player over USB. macOS should work but has not been tried. Windows is not supported.

**microSD card:** FAT32 or exFAT, any size. Put songs in a folder called `Music`. To copy songs, use the
original system: the player then shows up on the computer as a drive.

## What it looks like

| | | |
|:-:|:-:|:-:|
| ![](docs/screens/home.png) | ![](docs/screens/btfind.png) | ![](docs/screens/btok.png) |
| **Home.** Everything is one press away | **Bluetooth.** Searches by itself and highlights what it finds | **Connected.** One press on Play |
| ![](docs/screens/folder.png) | ![](docs/screens/playing.png) | ![](docs/screens/homeplay.png) |
| **Music.** Your folders, in order | **Now playing.** Live spectrum | **Keeps playing** while you do other things |
| ![](docs/screens/recorder.png) | ![](docs/screens/style.png) | ![](docs/screens/settings.png) |
| **Recorder.** Pause, continue, add marks | **Style.** Seven themes | **Settings** |

## Buttons

| Button | Menus | Now playing |
|---|---|---|
| **M** / **VOL** | up / down | louder / quieter |
| **Next** | open (Home: right; Bluetooth device: options) | next song |
| **Previous** | back (Home: left) | start of song, then previous song |
| **Play** | open, connect | pause |
| **Back** | back | back to the list, music keeps playing |
| **Hold Back** 2 s | power menu | power menu |

If it ever freezes, it restarts into the original system within a few seconds.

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
| Checked on a real player | starting, screen, reading a 512 GB exFAT card, finding Bluetooth devices, restart after a freeze |
| Checked in the simulator only | exact button layout, playing over Bluetooth, playing music in general, recorder, cards from 1 GB to 1.5 TB in FAT16, FAT32 and exFAT |
| Missing | permanent install, FLAC / AAC / OGG / Opus / WMA, the player's internal storage, FM radio, album art, video, photos, e-books, browsing by artist, copying files over USB |

Only players with the ATJ2157 chip can run it; `nocturne start` checks this first and stops otherwise.
Developed on an A02 with Bluetooth (drive name `AGP-A02T`).

## Building

See [docs/DEVELOPING.md](docs/DEVELOPING.md): firmware build, the PC simulator that runs the real interface, and
how releases are made.

## Credits and license

MIT. Built on the excellent [A02-OS](https://github.com/TheWirelessPhoenix/a02-os); see [NOTICE.md](NOTICE.md).
Not affiliated with AGPTEK or Actions Semiconductor. Use at your own risk.
