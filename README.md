# Nocturne

[![Tests](https://github.com/MBrassey/nocturne/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/MBrassey/nocturne/actions/workflows/test.yml)

Nocturne is a free system for the **AGPTEK A02**, a small music player with a 1.8 inch screen. It plays music over Bluetooth or a cable,
and has FM radio, a recorder, a clock with an alarm, a step counter, books, photos and videos.

![In teal: Home, folders with covers, a song that plays, the radio, the clock and the steps of a day](docs/hero.png)

It starts in teal. You can choose eight more colors, or [your own pictures and colors](docs/MANUAL.md#make-it-yours).

![Home and the startup picture in eight more colors: Blue, Purple, Pink, Red, Orange, Yellow, Green and Grey](docs/screens/themes.png)

**[Install it](#install-it)** · [Put songs on it](#put-songs-on-it) · [What it can do](#what-it-can-do) · [The player](#the-player) ·
[Limits](#limits) · **[Manual](docs/MANUAL.md)** · [What is new](CHANGELOG.md) · [For developers](docs/DEVELOPING.md)

## Install it

You need the A02 with Bluetooth, a computer with Linux, and a USB cable that also carries data (some only charge). Connect one player at a
time.

1. Open a terminal, paste this line and press Enter. It asks for your computer password once, to let you use the player
   over USB. If a program is missing, it says what to type.

   ```sh
   curl -fsSL https://raw.githubusercontent.com/MBrassey/nocturne/main/install.sh | sh
   ```

2. Plug in the player and switch it on. If it asks what the cable is for, choose **Charge & transfer**. Then type:

   ```sh
   nocturne install
   ```

3. Leave the player connected and the computer awake. After a few dark seconds the player shows how far it is. It takes a
   minute or two, and the player may restart in between. The computer says when it is done and you can unplug the player.

Good to know:

- **Is yours the right one?** A computer shows it as a drive called `AGP-A02T`. Players that look the same can be different inside: these
  are recognized and left alone. `nocturne check` says what yours is, and changes nothing.
- **A new version** comes the same way: `nocturne install`. Your settings stay. [Versions before 0.9](docs/MANUAL.md#a-new-version) need
  one step more.
- **Back to the original system:** `nocturne restore`. The computer keeps a checked copy of it before it writes anything.
- **Interrupted, or the screen stays dark?** [The manual](docs/MANUAL.md#if-the-installation-stops) says what to do.

## Put songs on it

1. Connect the player to a computer. The player asks: choose **Copy files**. The computer then shows it like a USB stick.
2. Copy folders with songs into `Music` on its microSD card. Photos, videos and books have
   [folders of their own](docs/MANUAL.md#copy-songs-and-other-files).
3. Eject it on the computer. When the player says **Unplug now**, pull out the cable.

Or let the computer do it, for songs, photos, videos, books and playlists. One command puts them into the right folders, and
[converts what the player cannot use](docs/MANUAL.md#one-command-for-everything), such as MP4, HEIC, Opus or EPUB:

```sh
nocturne add holiday.mp4
```

**Both ways need a microSD card for now,** as Nocturne does not write to the player's own storage yet. Without a card,
[the original system](docs/MANUAL.md#without-a-card) opens that storage for the computer, and Nocturne plays what you put there.

## What it can do

<!-- The titles of these tables end with no-break spaces: so all first columns are about equally wide. -->

| It has                      | |
|:---|:---|
| **Music** | folders with the covers of your albums; all songs by artist, album and genre, and a search; playlists and your favorites; lyrics in time with the song; in order, shuffled, repeated |
| **Sound** | Bluetooth headphones and loudspeakers, found again when you switch the player on; headphones with a cable, the loudspeaker inside; an equalizer with ten sounds and one of your own; a limit for the volume, for children |
| **FM radio** | 87.5 to 108 MHz, or the channels of America or Japan, in stereo; finds the stations by itself, shows their names and texts, keeps 40 of them, and records what you hear |
| **Recorder** | for voices and sounds, as WAV files; with pause, and marks to find a place again |
| **Clock** | an alarm that also switches the player on, a stopwatch, a timer, and a calendar with the moon |
| **Steps** | counts all day; day, week, month, your goal, and single walks |
| **Books** | open where you stopped; chapters, bookmarks, three sizes of letters |
| **Photos** | nine at a time side by side, then each on the whole screen; turned, enlarged, or as a slideshow |
| **Videos** | fill the screen, or show the whole picture; go on where you stopped |
| **Files** | copies, moves and deletes without a computer; checks and formats a card |
| **Battery** | the player switches itself off when it is left alone, or when you fall asleep, and goes on with your song where it stopped |

| It plays and shows | |
|:---|:---|
| **Songs** | MP3, MP2, AAC and M4A, OGG, WMA; FLAC, APE and WAV up to 24 bits and 96 kHz. [What plays exactly](docs/MANUAL.md#kinds-of-songs) |
| **Covers** | JPEG, PNG and BMP beside the songs, or the picture inside a song |
| **Playlists** | M3U, M3U8 and PLS from a computer |
| **Lyrics** | LRC files beside the songs |
| **Books** | text files |
| **Photos** | JPEG, BMP and GIF of any size, also moving ones |
| **Videos** | AVI with JPEG pictures, and AMV |
| **With a computer** | `nocturne add` [converts most others](docs/MANUAL.md#one-command-for-everything): Opus, Apple Lossless, AIFF; PNG, WebP, HEIC, raw files; MP4, MKV, MOV, WebM; EPUB, PDF, Word |
| **Names** | in Latin, Cyrillic, Greek, Armenian, Georgian, Hebrew, Arabic, Chinese, Japanese, Korean and Thai letters |
| **Cards** | microSD up to 2 TB, with FAT16, FAT32 or exFAT |

## The player

The maker publishes no data sheet. This is what is inside; [the hardware](docs/HARDWARE.md) has much more, and says where each line comes
from.

| Hardware                 | |
|:---|:---|
| **Size and weight** | 90 × 39 × 8 mm, 30 g, says the maker |
| **Screen** | 1.8 inch, 128 × 160 pixels, 65,536 colors in use (262,144 possible) |
| **Main chip** | Actions ATJ2157: ARM Cortex-M4 with floating point numbers |
| **Speed** | 96, 144 or 192 MHz with Nocturne, as much as a song, a film or a photo needs, and 24 while it waits; 3 to 300 MHz with the original system |
| **Working memory** | 320 KB |
| **Storage** | 64 GB in the player that was measured; the maker's manual names 8 and 16 GB |
| **Card** | microSD, 4 data lines at 24 MHz |
| **Sound** | stereo, 16 or 24 bits, 8 to 96 kHz; Nocturne uses 16 bits and up to 48 kHz |
| **Headphones** | 3.5 mm jack; the player notices the plug |
| **Built in** | one loudspeaker, one microphone |
| **Bluetooth** | 5.3, a chip of its own (Actions ATS2851): sends sound to headphones and loudspeakers |
| **Radio** | RDA5807FP: 50 to 115 MHz, stereo, RDS |
| **Battery** | built in, lithium; 420 mAh, charged in 2 hours, says the maker. How long it lasts with Nocturne has not been measured |
| **Clock** | goes on while the player is off, and can switch it on |
| **Buttons** | eight, two of them only for the volume. Other versions have none for it, or a slide switch as well |
| **USB** | 2.0 with 480 Mbit/s; for charging and copying, not for USB sticks |
| **Motion sensor** | for three directions, of the family MiraMEMS DA217; for the step counter. Not every version of the player has one |
| **Not inside** | Wi-Fi, camera, touch screen |

## Limits

**For now Nocturne never writes to the player's own storage.** Songs there play, and your settings are kept. But recordings, favorites,
and moving or deleting files need a microSD card. Without one the player also [forgets some things](docs/MANUAL.md#without-a-card) when it
is switched off.

| It cannot                  | |
|:---|:---|
| **Songs** | play them faster or slower; repeat a part; play those with copy protection |
| **Other kinds of files** | play or show MP4, HEIC, PNG, Opus or EPUB before [a computer has changed them](docs/MANUAL.md#one-command-for-everything) |
| **Radio** | play without a cable in the headphone jack: that is the antenna; digital radio (DAB) |
| **Recorder** | record as MP3 |
| **Files** | give new names, or make new folders |
| **Menus** | speak another language than English |
| **Installing** | with Windows; with macOS nobody has tried it |

In some of this [the original system can do more](docs/MANUAL.md#compared-with-nocturne).

## How far it is tested

Every part has tests that run on a computer. A simulator runs the same code, with cards and with models of the built-in storage, the
radio, the Bluetooth chip and the USB controller: with power cuts, cards that are pulled out, slow cards, damaged files, and buttons
pressed at random. That says much, but it is not the player. So this is what has been seen on a real one:

| Seen on a real player | |
|:---|:---|
| **Installing and upgrading** | over USB, with every byte read back. An upgrade took 34 to 40 seconds. Two installations were broken off on the computer, one after its first requests to write, one right before the last step: the same command, run again, finished them |
| **185 MP3 songs** in the built-in storage | read back and compared with the originals, byte by byte. All that is on it, 830 MB, took three minutes |
| **Other kinds of songs** | twelve, among them FLAC with 24 bits and 96 kHz, APE, OGG, WMA, AAC and MP2: no gap in the sound |
| **All menus, settings and programs,** and the radio | 15 runs through them while songs play, and 14 minutes with 1,277 buttons at random: no gap in the sound |
| **The screen** dark and lit again with music | ten times, without a gap |
| **All screens** | read out of the display's own memory and compared with the simulator's |
| **Videos** | one with 24 pictures a second, filling the screen and whole: 23.9 to 24.1 were shown. One with 30: none of about 1,000 was left out. No gap in the sound |
| **Photos and books** | a photo of 12 megapixels, a folder with nine beside each other, the bars of a slideshow; text files, also in Chinese |
| **The buttons** | act after 10 to 40 ms, in the dark after 22 to 48. The next screen is there after 20 to 180 ms |
| **As a drive at a computer** | 31 files, 108.6 MB, read twice with the same contents, 2.5 MB a second; ejected, broken off and begun again, many times over |
| **Also** | the startup picture; switching off, and on again with **Play**; the computer sends the running player into USB recovery by itself |

- **Used by its owner:** music over Bluetooth and from the loudspeaker; the picture that moves with the sound; the sounds at the start and
  at the end; a 512 GB card with exFAT.
- **Works on a real player, not yet judged by ear:** the radio (its chip answers, stations are searched); the equalizer; the limit for the
  volume.
- **Only in the simulator so far:** the recorder; how exactly steps are counted; an alarm that switches the player on; copying onto a card
  from a computer; other cards from 1 GB to 2 TB; headphones with a cable; an installation during which the cable is pulled out.
- **Not switched on yet:** writing to the built-in storage. Songs there are only read. The settings are kept all the same, with a card or
  without.

## Credits and license

**Something does not work?** [Tell us](https://github.com/MBrassey/nocturne/issues/new/choose). [How to take part](CONTRIBUTING.md) ·
[Security](SECURITY.md)

MIT. Built on the excellent [A02-OS](https://github.com/TheWirelessPhoenix/a02-os); see [NOTICE.md](NOTICE.md).
Not affiliated with AGPTEK or Actions Semiconductor. Use at your own risk.
