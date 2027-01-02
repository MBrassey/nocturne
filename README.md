# Nocturne

[![Tests](https://github.com/MBrassey/nocturne/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/MBrassey/nocturne/actions/workflows/test.yml)

Nocturne is a free system for the **AGPTEK A02**, a small music player with a 1.8 inch screen. It plays music over Bluetooth or a cable,
and has FM radio, a recorder, a clock with alarms, a step counter, books, photos and videos.

![In teal: Home, folders with covers, a song that plays, the radio, the clock and the steps of a day](docs/hero.png)

It starts in teal. You can choose eight more colors, or [your own pictures and colors](docs/MANUAL.md#make-it-yours).

![Home and the startup picture in eight more colors: Blue, Purple, Pink, Red, Orange, Yellow, Green and Grey](docs/screens/themes.png)

**[Install it](#install-it)** · [Put songs on it](#put-songs-on-it) · [What it can do](#what-it-can-do) · [The player](#the-player) ·
**[Manual](docs/MANUAL.md)** · [What is new](CHANGELOG.md) · [For developers](docs/DEVELOPING.md)

## Install it

You need:

- **the player:** the A02 with Bluetooth. A computer shows it as a drive called `AGP-A02T`.
- **a computer with Linux,** once, and the internet. Afterwards any computer copies music onto the player, and new versions of Nocturne, too.
  Windows cannot do the first installation, and on a Mac nobody has tried it: [what to do then](docs/MANUAL.md#no-linux-at-hand).
- **a USB cable** that also carries data. Some only charge.

Open a terminal and do this, one after the other. Each line ends by saying what comes next.

**1. Get Nocturne onto the computer.**

```sh
curl -fsSL https://raw.githubusercontent.com/MBrassey/nocturne/main/install.sh | sh
```

It asks for your computer password once: to let you use the player, and to install what is missing (`gcc`, `bsdtar`, `libusb` and `ffmpeg`).
At the end it says `Done. Now plug in the player, switch it on, and type:  ~/.local/bin/nocturne install`.

You have this whole repository already, from `git clone` or as a ZIP file? Then type `sh install.sh` in its folder instead.

**2. Connect the player,** straight to the computer, and switch it on. Stop the music on it. If it asks what the cable is for, choose
**Charge & transfer**. Connect no second player.

**3. Put Nocturne on it.**

```sh
~/.local/bin/nocturne install
```

Leave the cable in and the computer awake. After a few dark seconds the player shows how far it is, and it may restart in between. At the end
the computer says that Nocturne starts, and `You can unplug it.`

| How long it takes | Usually | At most |
|:---|:---|:---|
| **Step 1** | less than a minute | 10 minutes, if programs are missing and the internet is slow |
| **Step 3,** the first time | 3 minutes | 20 minutes with slow internet: once it gets 64 MB from the maker |
| **Step 3,** later | 1 minute | 10 minutes |

**Interrupted, or something went wrong?** Connect the player and type the same line again. It goes on where it was, whatever has happened.
If the screen stays dark, [the manual](docs/MANUAL.md#if-the-installation-stops) says what to do.

Good to know:

- **Is yours the right one?** Players that look the same can be different inside. These are recognized and left alone.
  `~/.local/bin/nocturne check` says what yours is, and changes nothing.
- **A new version** comes the same way, with step 2 and 3. Your settings stay. [Versions before 0.9](docs/MANUAL.md#a-new-version) need one step
  more. From 1.0 on, the player also takes it [from one file](docs/MANUAL.md#from-one-file), with any computer.
- **Back to the original system:** `~/.local/bin/nocturne restore`. The computer keeps a checked copy of it before it writes anything.
- **Without a terminal,** from a script or another program, it all works, too. No command waits for an answer that cannot come. If it takes
  your password and no window can ask for that, it says which line you have to type in a terminal once, and ends. A command ends with 0 if
  all is done, and with another number if not. Then its last lines say why, and what to do.

## Put songs on it

With any computer:

1. Connect the player. It asks what the cable is for: choose **Copy files**. The computer then shows it like a USB stick.
2. Copy folders with songs into `Music`, in the player's own storage or on its microSD card. Photos, videos and books have
   [folders of their own](docs/MANUAL.md#copy-songs-and-other-files).
3. Eject it on the computer. When the player says **Unplug now**, pull out the cable.

Or let the computer with Linux do it. Connect the player, switch it on, and type one line. It puts all your music on the player, in the
folders that you have:

```sh
~/.local/bin/nocturne add ~/Music
```

It [converts what the player cannot use](docs/MANUAL.md#one-command-for-everything), and also takes photos, videos, books and playlists,
even if all of them are in one folder. First it says how long it may take. At the end it says how much of each was added, what was left out
and why, and then `You can unplug the player.` The same line later only adds what is new. Another player gets the same with the same line,
and sooner.

## What it can do

<!-- The titles of these tables end with no-break spaces: so all first columns are about equally wide. -->

| It has                      | |
|:---|:---|
| **Music** | folders with the covers of your albums; all songs by artist, album and genre, and a search; playlists and your favorites; lyrics in time with the song; two pictures that move with the sound; in order, shuffled, repeated; faster and slower with the same pitch; a part over and over; audiobooks and podcasts go on where you stopped |
| **Sound** | Bluetooth headphones and loudspeakers, found again when you switch the player on; headphones with a cable, the loudspeaker inside; an equalizer with ten sounds and one of your own; a limit for the volume, for children |
| **FM radio** | 87.5 to 108 MHz, or the channels of America or Japan, in stereo; finds the stations by itself, shows their names and texts, keeps 40 of them, and records what you hear |
| **Recorder** | for voices and sounds, as MP3 or WAV files; with pause, a noise filter, and marks to find a place again; and afterwards in nine other voices, from a robot to a whisper |
| **Clock** | a stopwatch, a timer, and a calendar |
| **Alarms** | 24 of them, each with its own days, volume, and a tune or any song. They also switch the player on |
| **Steps** | counts all day; each day a ring of light, the month at a glance, a goal that fits you, and single walks that are kept |
| **Pulse** | an instrument that plays by itself: up to four shapes turn, and each corner that passes the top sounds. Twelve patterns, and your own |
| **Liquid** | shines, flows where you tilt the player, splashes when you shake it, and moves with the beat |
| **Books** | pages like those of a printed book; they open where you stopped; chapters, bookmarks, three sizes of letters |
| **Photos** | nine at a time side by side, then each on the whole screen; turned, enlarged, or as a slideshow |
| **Videos** | chosen by their pictures; fill the screen, or show the whole picture; go on where you stopped, and with the next one |
| **Files** | copies, moves and deletes without a computer, gives new names and makes folders; checks and formats a card |
| **Menus** | in [31 languages](docs/MANUAL.md#language); a player starts in English |
| **Battery** | the player switches itself off when it is left alone, or when you fall asleep, and goes on with your song where it stopped. While it charges, a liquid fills the screen as the battery fills up |

| It plays and shows | |
|:---|:---|
| **Songs** | MP3, MP2, AAC and M4A, OGG, WMA; FLAC, APE and WAV up to 24 bits and 96 kHz; all without copy protection. [What plays exactly](docs/MANUAL.md#kinds-of-songs) |
| **Covers** | JPEG, PNG and BMP beside the songs, or the picture inside a song |
| **Playlists** | M3U, M3U8 and PLS from a computer |
| **Lyrics** | LRC files beside the songs |
| **Books** | EPUB, text files |
| **Photos** | JPEG, PNG, BMP and GIF, straight from a camera or a phone, also moving ones |
| **Videos** | AVI with JPEG pictures, and AMV |
| **With a computer** | `nocturne add` [converts most others](docs/MANUAL.md#one-command-for-everything): Opus, Apple Lossless, AIFF; WebP, HEIC, raw files; MP4, MKV, MOV, WebM; PDF, Word, FB2 |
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
| **Card** | microSD, 4 data lines at up to 48 MHz: 23 MB a second were measured, twice as much as the original system can reach |
| **Sound** | stereo, 16 or 24 bits, 8 to 96 kHz; Nocturne uses 16 bits and up to 48 kHz |
| **Headphones** | 3.5 mm jack; the player notices the plug |
| **Built in** | one loudspeaker, one microphone |
| **Bluetooth** | 5.3, a chip of its own (Actions ATS2851): sends sound to headphones and loudspeakers |
| **Radio** | RDA5807FP: 50 to 115 MHz, stereo, RDS. A cable in the headphone jack is its antenna |
| **Battery** | built in, lithium; 420 mAh, charged in 2 hours, says the maker. How long it lasts with Nocturne has not been measured |
| **Clock** | goes on while the player is off, and can switch it on |
| **Buttons** | eight, two of them only for the volume. Other versions have none for it, or a slide switch as well |
| **USB** | 2.0 with 480 Mbit/s; for charging and copying, not for USB sticks |
| **Motion sensor** | for three directions, of the family MiraMEMS DA217; for the step counter, for photos and videos that turn with the player, for Liquid and Pulse. Not every version of the player has one |
| **Not inside** | Wi-Fi, digital radio (DAB), camera, touch screen |

## How far it is tested

Every part has tests that run on a computer. A simulator runs the same code, with cards and with models of the built-in storage, the
radio, the Bluetooth chip and the USB controller: with power cuts, cards that are pulled out, slow cards, damaged files, and buttons
pressed at random. That says much, but it is not the player. So this is what has been seen on a real one:

| Seen on a real player | |
|:---|:---|
| **Installing and upgrading** | over USB, with every byte read back. An upgrade took 34 to 40 seconds. Two installations were broken off on the computer, one after its first requests to write, one right before the last step: the same command, run again, finished them |
| **185 MP3 songs** in the built-in storage | read back and compared with the originals, byte by byte. All that is on it, 830 MB, took three minutes |
| **Other kinds of songs** | twelve, among them FLAC with 24 bits and 96 kHz, APE, OGG, WMA, AAC and MP2: no gap in the sound |
| **Other speeds** | one song each as FLAC with 24 bits and 96 kHz, OGG, WMA, M4A, MP2 and MP3, from 0.75 to 2 times as fast, and a WAV with 24 bits and 96 kHz up to 1.75 times: they keep to it within 2 percent, without a gap |
| **A part of a song** | over and over; saved as a recording of its own; that one heard in four other voices, and saved in two of them |
| **All menus, settings and programs,** and the radio | 15 runs through them while songs play, and 57 minutes with 4,800 buttons at random, with a 512 GB card in it: no gap in the sound |
| **A long recording** on a card | 88 minutes: goes on where it stopped, also when another song has played meanwhile |
| **The screen** dark and lit again with music | ten times, without a gap |
| **All screens** | read out of the display's own memory and compared with the simulator's |
| **A memo of two minutes** | as MP3, and as WAV with the noise filter, with a pause, marks and a dark display: recorded onto a card, played from mark to mark, copied and deleted again. 1,105 pieces of sound in a row came within 3 ms of their time: none is missing |
| **Videos** | one with 24 pictures a second, filling the screen and whole: 23.9 to 24.1 were shown. One with 30: none of about 1,000 was left out. No gap in the sound |
| **Photos and books** | JPEG and PNG, up to 12 megapixels, a folder with nine beside each other, the bars of a slideshow; text files, also in Chinese, and EPUB |
| **Other scripts** | 300 songs with names in Chinese, Korean, Japanese, Arabic and Hebrew run by, then 100 pages of a Chinese book, while a FLAC with 24 bits and 96 kHz plays: no gap in the sound |
| **The buttons** | act after 10 to 40 ms, in the dark after 22 to 48. The next screen is there after 20 to 180 ms |
| **As a drive at a computer** | a card is read with 20 MB a second and written with 18, the built-in storage read with 7; every byte compared; ejected, broken off and begun again, many times over. 90 minutes of such traffic without a pause: no error |
| **`nocturne add`** | films, photos, a book and a song of a kind that the player cannot use, converted and put onto the card |
| **Also** | the startup picture; switching off, and on again with **Play**; the computer sends the running player into USB recovery by itself |

- **Used by its owner:** music over Bluetooth and from the loudspeaker; the picture that moves with the sound; the sounds at the start and
  at the end; the liquid while the player charges, which way it flows when the player is tilted, and its bubbles; a 512 GB card with exFAT.
- **Works on a real player, not yet judged by ear:** the radio (its chip answers, stations are searched); the equalizer; the limit for the
  volume.
- **Only in the simulator so far:** recordings that last for hours; how exactly steps are counted; an alarm that switches the player on; new
  names for files; other cards from 1 GB to 2 TB; headphones with a cable; an installation during which the cable is pulled out.

## Credits and license

**Something does not work?** [Tell us](https://github.com/MBrassey/nocturne/issues/new/choose). [How to take part](CONTRIBUTING.md) ·
[Security](SECURITY.md)

MIT. Built on the excellent [A02-OS](https://github.com/TheWirelessPhoenix/a02-os); see [NOTICE.md](NOTICE.md).
Not affiliated with AGPTEK or Actions Semiconductor. Use at your own risk.
