# Nocturne

A fast, good-looking replacement system for the **AGPTEK A02** family of small MP3 players
(Actions ATJ2157 chip, 128×160 screen), built around two things: playing music and easy Bluetooth.

![Startup, Home, Now playing and Bluetooth](docs/hero.png)

Nocturne is installed for good and starts by itself; the original system stays on the player next to it. It is made for
the A02 with Bluetooth and its firmware of July 2025. Any other player is recognised and left alone.

> **Status:** version 0.4.4 is installed on a real player and in its last tests. The newest *release* is still 0.3.0,
> which only runs from memory until the player is switched off: the steps below apply from the next release on.

## Get it

You need a computer with Linux and a USB cable that also carries data (some only charge). Connect one player at a time.

1. Open a terminal, paste this line and press Enter. It asks for your computer password once, to let you use the player
   over USB. If a program is missing, it says what to type.

   ```sh
   curl -fsSL https://raw.githubusercontent.com/MBrassey/nocturne/main/install.sh | sh
   ```

2. Plug in the player, switch it on, and type:

   ```sh
   nocturne install
   ```

3. Leave the player connected and the computer awake. After a few dark seconds the player shows how far it is. It takes
   about a minute. When the player restarts by itself, it is done, and you can unplug it.

It saves a checked copy of the original system on the computer first, then writes, and compares every byte.

**Upgrading** is the same: `nocturne install` gets the newest version first. (With version 0.3.0, do step 1 again before.)
The computer cannot see a player that runs Nocturne, so connect the cable and choose on the player **Settings**, then
**USB recovery** (near the end of the list), then **Yes, go there**. In older versions it is in the power menu: hold
**Back** for 2 seconds. The screen goes dark; that is right. If the menu cannot be reached, switch the player off, then
on again, and keep **Play** pressed for 10 seconds while it starts.

**If something goes wrong**

- **Interrupted** (cable pulled, computer asleep, window closed): connect the player and run the same command again. If
  writing had begun, the player has no system until then and waits for the computer with a dark screen. Another computer
  can finish it too.
- **The screen stays dark, or the number stands still for more than a minute:** pull the cable out, hold **Play** for 30
  seconds, let go, and connect it again. Do not do that while the player shows "Installing" and the number goes up.
- **Nocturne freezes:** it restarts by itself within a few seconds. If not, hold **Back** for 8 seconds, then let go.
  (That only works while Nocturne runs, not in USB recovery.)
- **Nocturne does not start:** if it fails to run for a minute three times in a row, the player starts the original
  system by itself.

**Other commands and choices**

- **Original system:** hold **M** while switching on, or choose it in Settings. Its settings are reset once.
- **Removing Nocturne:** `nocturne restore`. **Only trying it**, without changing the player: `nocturne start`.
  **Versions:** `nocturne status`.

The first installation downloads the maker's official update (64 MB) to prepare the maker's own USB files on your
computer. For that it needs a C compiler and a program that opens `.rar` files (`bsdtar` or `unrar`), once. Python 3.8 or
newer, curl and libusb are always needed; most Linux desktops have them. macOS has not been tried, and probably does not
let go of the player's drive. Windows is not supported.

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
| **Next** | open (Home and folder pictures: right; Bluetooth device: options) | next song (hold: wind forward) |
| **Previous** | back (Home and folder pictures: left) | start of song, then previous song (hold: wind back) |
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

## Make it yours

Put your own pictures and colors on the card, in a folder called `Style`:

| File | What |
|---|---|
| `boot.bmp` | startup picture, 128×160, 24-bit |
| `wallpaper.bmp` | behind Home, 128×160, 24-bit |
| `theme.txt` | colors and name, for example `accent = #ff8800` and `title = Kitchen Pod` |

`mkstyle.py` makes these from any pictures. It needs Pillow for Python (Debian/Ubuntu: `python3-pil`):

```sh
python3 ~/.local/share/nocturne/current/tools/mkstyle.py /path/to/card --boot photo.jpg --wallpaper sky.png --title "Kitchen Pod" --color accent=#ff8800
```

## Works / does not work yet

| | |
|---|---|
| Used on a real player | permanent installation, browsing a 512 GB exFAT card, music over Bluetooth, visualizer, settings, restart after a freeze |
| Not tested thoroughly on a real player | built-in speaker, wired headphones, recorder |
| Checked in the simulator only | cards from 1 GB to 1.5 TB in FAT16, FAT32 and exFAT; interrupted installation |
| Missing | FLAC / AAC / OGG / Opus / WMA, the player's internal storage, FM radio, album art, video, photos, e-books, browsing by artist, copying files over USB |

Only players with the ATJ2157 chip can run it; `nocturne` checks this first and stops otherwise.
Developed on an A02 with Bluetooth (drive name `AGP-A02T`).

## Building

See [docs/DEVELOPING.md](docs/DEVELOPING.md): firmware build, the PC simulator that runs the real interface, and
how releases are made.

## Credits and license

MIT. Built on the excellent [A02-OS](https://github.com/TheWirelessPhoenix/a02-os); see [NOTICE.md](NOTICE.md).
Not affiliated with AGPTEK or Actions Semiconductor. Use at your own risk.
