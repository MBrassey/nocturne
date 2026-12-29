# Nocturne

A fast, good-looking replacement system for the **AGPTEK A02** family of small MP3 players
(Actions ATJ2157 chip, 128×160 screen), built around two things: playing music and easy Bluetooth.

![Startup, Home, Now playing and Bluetooth](docs/hero.png)

Nocturne is installed for good and starts by itself; the original system stays on the player next to it. It is made for
the A02 with Bluetooth and its firmware of July 2025. Any other player is recognised and left alone.

> **Before you install:** this page describes the coming release. The newest published one, 0.3.0, is much older: it only
> runs until the player is switched off. Wait for the next one on the
> [releases page](https://github.com/MBrassey/nocturne/releases).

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

**Songs** go in a folder called `Music`, on a microSD card or on the player's built-in storage. To copy them, use the
original system (hold **M** while switching on): both then show up on the computer as drives.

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

## Specifications

**Music**

| | |
|---|---|
| Formats | MP3 at any constant or variable bitrate; WAV, 16-bit, mono or stereo, the usual sample rates from 8 to 96 kHz |
| Titles | song and artist from ID3 tags, otherwise the file name; accented letters are shown |
| Order | in order or shuffled, each with repeat off, all or one |
| Playback | winding in steps of 5 seconds, sleep timer of 15, 30 or 60 minutes, goes on where it stopped after switching off |
| Library | folders in folders, thousands of songs in one folder, a picture for each folder (`cover.bmp`, 96×96, 24-bit) |
| Listening | Bluetooth, wired headphones, built-in speaker; pauses when headphones are unplugged or lost |

**Bluetooth**

| | |
|---|---|
| Devices | headphones and speakers; shows up to 10, remembers paired ones and connects to the last one by itself |
| Control | play, pause, next, previous and volume from the headphones |
| Lost connection | the music pauses, never jumps to the speaker, and the player tries 4 times to get the headphones back |

**Storage**

| | |
|---|---|
| microSD | FAT16, FAT32 and exFAT; used on a real player with 512 GB, simulated from 1 GB to 1.5 TB |
| Built-in storage | played from when no card is in; reading only, so settings, the place in a song and recordings need a card |
| Copying songs | through the original system (hold **M** while switching on), which shows both as drives |

**Everything else**

| | |
|---|---|
| Recorder | WAV, 16-bit mono, 24 kHz, with pause and marks |
| Screen | 128×160, seven themes plus your own, visualizer driven by the sound, adjustable brightness, switches off by itself |
| Safety | restarts by itself after a freeze and keeps a record of it; settings survive a power loss while saving |
| Size | under 100 KB, without Linux or any other system underneath |
| Player | AGPTEK A02 with Bluetooth, Actions ATJ2157 (ARM Cortex-M4), drive name `AGP-A02T`; `nocturne` checks this first and stops otherwise |

**Not supported:** FLAC, AAC, OGG, Opus and WMA, playlist files, browsing by artist, album art inside songs, FM radio,
video, photos, e-books, copying files over USB while Nocturne runs.

**How far it is tested**

| | |
|---|---|
| On a real player | installing, startup logo, a 512 GB exFAT card, music over Bluetooth, visualizer, menus and settings |
| Not thoroughly on a real player | wired headphones, recorder |
| In the simulator only | other card sizes, installation interrupted at every step |

## Building

See [docs/DEVELOPING.md](docs/DEVELOPING.md): firmware build, the PC simulator that runs the real interface, and
how releases are made.

## Credits and license

MIT. Built on the excellent [A02-OS](https://github.com/TheWirelessPhoenix/a02-os); see [NOTICE.md](NOTICE.md).
Not affiliated with AGPTEK or Actions Semiconductor. Use at your own risk.
