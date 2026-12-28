# Nocturne

A fast, good-looking replacement system for the **AGPTEK A02** family of small MP3 players
(Actions ATJ2157 chip, 128×160 screen), built around two things: playing music and easy Bluetooth.

![Startup, Home, Now playing and Bluetooth](docs/hero.png)

> **Status: early.** The released version is started over USB and runs from the player's memory: switching the player
> off brings back the original system, and nothing is written to its own storage. Permanent installation is written and
> passes its rehearsals, but is still being proven on a real player, so it is not in a release yet.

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

These are of the coming version, drawn by the PC simulator, which runs the real interface.

| | | |
|:-:|:-:|:-:|
| ![](docs/screens/home.png) | ![](docs/screens/folders.png) | ![](docs/screens/folder.png) |
| **Home.** Everything is one press away | **Music.** Folders as tiles with their covers | **A folder.** Any number of songs |
| ![](docs/screens/playing.png) | ![](docs/screens/paused.png) | ![](docs/screens/homeplay.png) |
| **Now playing.** A visualizer driven by the sound itself; the orbit shows the place in the song | **Paused.** Previous, play and next stay in view | **Keeps playing** while you do other things |
| ![](docs/screens/btfind.png) | ![](docs/screens/btok.png) | ![](docs/screens/recorder.png) |
| **Bluetooth.** Switches on and searches by itself | **Connected.** One press on Play | **Recorder.** Pause, continue, add marks |
| ![](docs/screens/style.png) | ![](docs/screens/settings.png) | ![](docs/screens/boot.png) |
| **Style.** Seven themes | **Settings,** with a sleep timer | **Startup picture,** or your own |

**Folder covers:** put a 96x96, 24-bit `cover.bmp` in a music folder.

## Buttons

| Button | Menus | Now playing |
|---|---|---|
| **M** / **VOL** | up / down | louder / quieter |
| **Next** | open (Home and folders: right; Bluetooth device: options) | next song; hold to wind forward |
| **Previous** | back (Home and folders: left) | start of song, then previous song; hold to wind back |
| **Play** | open, connect | pause |
| **Back** | back | back to the list, music keeps playing |
| **Hold Back** 2 s | power menu | power menu |

**Bluetooth drops:** the music pauses and Nocturne tries to get the headphones back, then goes on by itself. It never
switches to the built-in speaker unless you choose it. The buttons on the headphones control the music from the music and
menu screens, also with the screen dark.

If it ever freezes, it restarts within a few seconds. Holding **Back** for 8 seconds restarts it by hand.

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
| Checked on a real player | starting, screen, a 512 GB exFAT card, playing MP3 over Bluetooth and the built-in speaker, the visualizer, restart after a freeze |
| Checked in the simulator only | recorder, reconnecting after a Bluetooth drop, cards from 1 GB to 1.5 TB in FAT16, FAT32 and exFAT |
| Being tested | permanent installation (it saves the original system first, and `restore` puts it back), hours of playback |
| Missing | FLAC / AAC / OGG / Opus / WMA, the player's internal storage, FM radio, album art, video, photos, e-books, browsing by artist, copying files over USB |

Only players with the ATJ2157 chip can run it; `nocturne start` checks this first and stops otherwise.
Developed on an A02 with Bluetooth (drive name `AGP-A02T`).

## Building

See [docs/DEVELOPING.md](docs/DEVELOPING.md): firmware build, the PC simulator that runs the real interface, and
how releases are made.

## Credits and license

MIT. Built on the excellent [A02-OS](https://github.com/TheWirelessPhoenix/a02-os); see [NOTICE.md](NOTICE.md).
Not affiliated with AGPTEK or Actions Semiconductor. Use at your own risk.
