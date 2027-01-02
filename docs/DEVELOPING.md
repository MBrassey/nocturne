# Developing

- [Build](#build) · [How it works](#how-it-works) · [Five things about this chip](#five-things-about-this-chip) · [Memory](#memory) ·
  [Parts read when needed](#parts-read-when-needed) · [Where the rest is](#where-the-rest-is)
- [Tests](#tests) · [Simulator](#simulator) · [On a real player](#on-a-real-player) · [Releasing](#releasing)
- [HARDWARE.md](HARDWARE.md): the chip, the pins, how the player starts. [MANUAL.md](MANUAL.md): what each screen and button does

## Build

The simplest way needs only `docker`: `tools/container.sh make -C os all` builds with
[the same tools for everybody](dev/ci.md#the-same-tools-for-everybody). Another compiler may make the system a few bytes too large.

Without it you need `arm-none-eabi-gcc`, `make`, a C compiler for the PC with its sanitizers, and Python 3, for the artwork with Pillow,
FreeType, the Noto Sans fonts and [that of Books](dev/text.md#the-typeface-of-books).

```sh
python3 tools/mkart.py && python3 tools/mkassets.py   # only after changing pictures, themes, icons or fonts
python3 tools/mklang.py                               # only after changing texts on the screen
make -C os all
python3 tools/nocturne.py start                       # runs your build on a player in USB recovery, without installing it
```

| Result | |
|---|---|
| `os/a02os.bin`, `os/more.bin`, `os/side.bin` | the system, in three parts; the first one brings along a fourth, and the fifth is `os/parts/fifth.bin` |
| `os/parts/*.bin` | what the system reads when it is needed: decoders, programs, the texts of the other languages |
| `os/boot/stub.bin` | the boot loader; `os/boot/second.bin` is its second half once more, for [updates](dev/start.md#updates) |
| `os/boot/panel.bin`, `os/boot/page.bin` | the installer's programs on the player |

`assets/boot.png` and `assets/wallpaper.png` are the built-in pictures. They are painted in the color of the theme Purple, and `mkart.py`
gives them those of [every theme](dev/themes.md#the-pictures). If the startup picture is damaged, a ring with a wave through it is drawn instead.

## How it works

One program in one loop: no threads, no heap, all memory laid out when it is built. The main loop is at the end of `shell/main.c`: buttons,
the clock, Bluetooth, the song, the storages, the picture, and again.

**Whatever takes longer than 20 ms calls `wdt_feed()` (`feed.c`) in between.** That feeds the watchdog, keeps the sound going, takes over
what the microphone heard, looks at the headphone jack, answers a computer at the cable, and restarts the player when Back is held for 8
seconds. So music plays on during any work, and nothing can hang for good.

**Whoever reads files calls `player_fill()` between two of them**, so that the song can read on. It is not called from `wdt_feed()`,
as no two reads may overlap.
A file that grows beside a song is written with `write_well()` (player.c): sector by sector, and before each the song reads as much as it
has room for. FatFs alone writes the file, both copies of the card's table and the folder in one go, and that takes some cards longer than
the 0.2 seconds a song has in memory. The next cluster of the file is taken before it is needed, in two steps (`f_ahead()` in fs.c).

A picture is drawn in strips of 20 rows (`gfx.c`): the function of a screen (`scene_...`) draws all of it each time, and only what falls
into the strip counts. So nothing flickers, everything can be half transparent, and there is no need for 40 KB of memory for a whole
picture. A partly redrawn picture has to equal a new one: the simulator compares them.

| Files in `os/src` | |
|---|---|
| **The menus** | |
| `shell/` | the screens, what the buttons do on them, the songs one after the other, and the main loop: a file for each subject. `shell.h` lists them, and has all that they know of each other. For the player they are compiled as one piece (`shell.c`), which takes 2 KB less |
| `library.c`, `shuffle.h` | folders of both storages, the order of play |
| `covers.c`; `cover*.c` | covers: drawing them; finding and making them |
| `lists.c`, `lyrics.c` | playlists and favorites; the words to a song |
| `ui.c`, `gfx.c` | rows and the title line; shapes and text |
| `viz.c`; `coverviz.c` | [the picture of the music](dev/visualizer.md), and the second one, a part read when needed |
| `glyphs.c`, `assets.c`, `typeface.h` | letters of all scripts; icons and fonts, packed; [the letters of Books](dev/text.md#the-typeface-of-books) |
| `lang.c`; `langapp.c`; `lang/*.txt` | the texts in the language that was chosen; the list to choose one from; the translations. The code has all texts in English |
| `style.c` | themes and own pictures |
| `settings.c`; `keep.c`; `kept.h` | what is remembered; what reads and writes it, a [part read when needed](#parts-read-when-needed); the piece of it that also a program before the system can read |
| `startup.h` | the startup picture in all themes, as it lies in a file |
| `powermenu.c` | the power menu, and how everything ends |
| `solid.h`; `orbit.c` | [solids and lines of light](dev/design.md#solids) for whoever includes it; the star that runs round the headphones, and [what turns in System](dev/system.md#the-list) |
| **Sound** | |
| `player.c`, `codec.h` | plays a song: reads ahead, feeds the sound queue, winds |
| `mp3.c`, `mp2.c`, `flac.c`, `aac.c`, `m4a.c`, `vorbis.c`, `wma.c`, `ape.c`, `wav.c`; `halve.h` | one kind of file each; halving of high rates, for those that can have them |
| `tags.c` | titles and artists |
| `eq.c` | equalizer |
| `audio.c` | the sound output and its queue |
| `chime.c` | the player's own sounds, a small synthesizer |
| `route.c`, `guard.c` | headphones or speaker: the rules, the hardware |
| **Radio** | |
| `bt.c`, `bt_hw.c` | Bluetooth |
| `radio.c`, `radio_hw.c`, `tapes.c` | FM radio; its recordings |
| `mp3enc.c` | [makes MP3](dev/mp3enc.md) of what the microphone or the radio brings |
| `quiet.c` | [takes the noise](dev/quiet.md) out of what the microphone brings |
| `voice.c`, `room.c` | [other voices](dev/voice.md#throat-and-mouth) for a recording; echo and hall |
| `wires.c` | the two wires that the radio's chip and the motion sensor share |
| **Programs** | |
| `app.c`, `load.c` | open and close programs; read parts of the system when they are needed |
| `libapp.c` with `lib*.h`; `bigapp.c` with `big*.h`; `fs.c` | Find music, here called the Library, and the same for [large collections](dev/library.md#large-collections); opens files straight from a folder's entry |
| `photos.c` with `photo_*.h` and `jpeg*.h` | Photos |
| `bookshelf.c`; `books.c`; `epubapp.c` with `epub*.h`; `bookcover.c` with `bookcover_*.h` | Books: [the shelf](dev/books.md#the-shelf) to choose from; the pages; what makes a text of an [EPUB](dev/epub.md), and what makes [its cover](dev/books.md#covers-of-epubs) |
| `toneapp.c`, `radioapp.c` | Equalizer, the radio's screens |
| `clockapp.c`; `alarmsapp.c`; `ringapp.c`, with `alarms.h`, `alarmplay.h`, `figures.h`, `solid.h` and `tunes.h` | Clock; Alarms; what rings, whatever else is open |
| `steps.c`; `stepsapp.c` with `steps_*.h`, `neon.h`, `solid.h` and `tilt.h` | Steps: what counts all the time; its pages |
| `pulseapp.c` with `shapes.c`; `synth.c` with `minute.c` and `patterns.h` | Pulse: the program and its picture; the instrument, and a minute of it as a file |
| `aboutapp.c`; `storesay.h` | [This player](dev/system.md): battery, storages, processor; what is said of a storage |
| `chargeapp.c` with `solid.h`; `liquidapp.c`; both with `liquid.h`, `liquid_light.h`, `held.h` and `tilt.h` | [the liquid while the player charges](dev/liquid.md), and in More |
| `shelf.c`; `videos.c`, `avi.h`; `mjpeg.c`; `film*.h` | Videos: the shelf to choose from; the film that plays, and its file; its pictures; what both programs need |
| `shelf.h` | what both shelves have in common: a folder, the way through it, and the name of what is chosen |
| `turned.c`, `tilt.h` | [pages that turn with the player](dev/videos.md#turning-with-the-player); how things sit around the display |
| `files.c`, `fileask.c`, `filejob.c`, `nameapp.c`, `namejob.c`, `card.c` with `file*.h`, `card_*.h` and `name_*.h` | Files: the lists; questions; copying and deleting; typing a name; what follows a new name; checking and formatting a card |
| `alarm.c` | what of the Clock is always there |
| `memos.c`; `recsetapp.c`; `recapp.c`, `recorder.c`, `adc.c` | Recorder: its list; how it is recorded; the screen while it records, from the microphone to a file, the sound input |
| `clipapp.c` with `clip.h`, `clip_signs.h` | [Voices and clips](dev/voice.md): a recording in another voice, or a part of a song, as a recording of its own |
| `chain.h`, `place.h` | long recordings in the player's own storage |
| `usbapp.c`, `usbdisk.c`, `usbalarm.c` | Copy files: what is on show; the player's drives; an alarm that rings meanwhile |
| `updateapp.c`; `nandplace.h`, `update.h`, `newfile.h` | [a new version from one file](dev/start.md#how-one-gets-onto-the-player); where it is written; what it looks like; how it is found |
| **Hardware** | |
| `diskio.c`, `sd.c`, `nand.c` | the storages below the file system |
| `lcd.c`, `keys.c`, `hold.h`, `glance.h`, `clock.c` | display; buttons, how long they are held, and those pressed during work that takes longer than a press; time |
| `speed.c` | [how fast the processor runs](#the-speed-of-the-processor): it follows the work |
| `feed.c` | what goes on during any wait |
| `power.c`, `recovery.c`, `crash.c` | switching off and restarting; USB recovery; the health record |
| `usbdev.c` | what a computer at the cable sees of the running player |
| `start.s`, `libc.c` | the first lines; the C library's few functions |
| `trial.c` | buttons pressed by a test on a real player |

## Five things about this chip

They cost days to find:

- The display and the storage chip share their data pins. The built-in storage may not be read in the middle of a picture, so never from
  `wdt_feed()`: reading ahead is the work of `player_fill()`, which is called where no picture is being sent. The one exception,
  [the drives](dev/drives.md) behind the power menu (`serve()` in `usbdisk.c`), asks `lcd_sends` first.
- USB and a change of the processor's clock do not go together: a transfer across that change never ends, and the whole player hangs with
  it until the cable is out. So `clock_start()` switches USB off before anything else, the clock stays as it is in USB recovery and
  [while a cable is in](dev/usb.md#while-nocturne-runs), and nothing ever sleeps with `wfi`. Whoever waits calls `delay()`: without a
  cable the processor then runs at 24 MHz, which saves power.
- A DMA channel sends the pictures, two pixels at a time and only out of the main memory. What has an odd number of pixels, begins
  at an address that cannot be divided by 4 or lies elsewhere, `lcd_blit()` leaves to the processor, which is eight times as slow;
  so `gfx_box()` draws one column more where that makes the number even. Should a transfer not end within 50 ms, the processor
  sends this picture and all others until the next start. `tools/player.py report` tells of it.
- Never call a function at a fixed address through a constant that the compiler can see: GCC 16 passes it on to other
  functions, takes the call for an error and removes the code behind it. See `theirs()` in `os/boot/loader.h`.
- The card, storage, USB and display controllers are given addresses in the main memory only. Elsewhere `diskio.c` copies. The USB
  controller also reads `0x158000`, where the variables of programs are, but what it writes there is lost, and its transfer ends as if all
  were well.

**While the light is off the display sleeps**, and most of its current is saved: `lcd_sleep()` where the light goes out, and
`backlight_on()` wakes it before there is light, whoever calls it. It keeps its picture and takes new ones meanwhile. Waking takes 120 ms.
A button in the dark that is for the sound (Play, Next, Previous, volume) is therefore done first: `wake()` only sends the display its
command, and `ticks()` draws and switches the light on afterwards.

## The speed of the processor

How fast the processor runs follows from what it has to do, and never from the name of a format (`speed.c`). How long decoding took,
and how long the sound plays that came of it, says what a song needs, three pieces at a time; all work together is measured four
times a second. Above 0.7 of 96 MHz it goes to 144, which needs no more voltage: the same work is done sooner and costs as much. Only a
song that would need three quarters of that gets 192 MHz, with a higher voltage. After three quiet seconds it goes back, from 192 after
ten. New code has nothing to do for this but to wait with `delay()`, and never within a decoder. Four rules go with it:

- `cpu_speed()` raises the voltage before the speed and lowers it after that. Nothing else writes that register. If the power unit does
  not take the higher voltage it stays at 144 MHz, until the next start.
- Never in the middle of an access to the built-in storage, which has its clock from the same PLL then, nor while the DMA brings a
  picture to the display or data from or to the card: they share the bus with the processor. `go()` asks the hardware before each change,
  as `wdt_feed()` is called there, too: after ten seconds in which nobody looked at the speed, USB asks for its own from in there
  (`speed_for_usb()`). It asks again until it gets it.
- So whatever fills the queue of the sound from in there stops as soon as the speed is too low for the song (`speed_too_low()`), and
  the next `delay()`, `player_fill()` or piece of the song brings the higher one. Otherwise it would go on for ever, too slowly.
- Never while USB is on. With the cable in USB waits for 144 MHz, and then they stay until the cable is out. That is enough for all work
  and nearly every song. One that needs 192 makes USB go off first; it comes back when no such song has played for ten seconds, or at
  once when the player is to be a drive.

A player that stopped working at 144 or 192 MHz stays at 96 in its next run. `tools/player.py load` shows how much there is to do,
`report` at what speed a run has ended, `SPEEDS=1` each change in the simulator.

## Memory

224 KB in one piece and three more blocks of 32 KB. `os/link.ld` places everything: what does not fit into one part of the system goes to
the next. It stops the build when there is no room left.

| Address | |
|---|---|
| `0x102000` | variables; first the live state that `tools/player.py` reads |
| `0x108580` | the fourth part of the system |
| `0x10a000` | the startup picture, until [its sound begins](dev/start.md#light-at-the-start); then the buffers of the sound, and variables behind them |
| `0x10f600` | the wallpaper, or a program |
| `0x112000` | stack, 24 KB; the MP3 decoder needs 17 KB of it |
| `0x118000` | the maker's USB loader while it runs; with `nocturne start` the second part of the system arrives here, and the third at `0x112000`. Later the fifth part of the system, variables, sound of the recorder and the radio, read-ahead |
| `0x120000` | the system, first part |
| `0x12b000` | the decoder in use, or the radio; before that what only the start needs |
| `0x130000` | one word: asks the boot program for USB recovery |
| `0x130010` | more of the first part, up to `0x137c00`: the boot loader reads whole sectors of 512 bytes, and the next one would go over what the boot loader tells the system |
| `0x137c00` | variables, in what that leaves free |
| `0x137d80` | what the boot loader has told the system: which version runs, and why (`os/src/update.h`) |
| `0x137da0` | survives a restart: what starts leave to each other for the [safety net](dev/net.md) |
| `0x137dc0` | survives a restart: the day and the wishes of the step counter |
| `0x137e00` | survives a restart: health record of this run and the last one, list of a test, notes to the boot loader |
| `0x158000` | more variables, among them what Music has on show, or the variables of a program; during [USB recovery](dev/start.md#usb-recovery) its interrupt table |
| `0x200000` | the third part of the system (12 KB); from `0x203000` the tables of the storage driver, from `0x204800` variables, from `0x205000` the driver's code, from `0x207b00` 1 KB for `nand.c`, from `0x207f00` 128 bytes of variables, and behind these what the boot program knows of the chips and the driver goes on reading |
| `0x300000` | the second part of the system |

DMA channels: 1 display, 2 sound output, 3 built-in storage, 4 card, 5 microphone and radio, 8 and 9 Bluetooth.

Where something goes can be said in the code (`hw.h`):

| | |
|---|---|
| `AT_START` | code that only the start needs. It lies where the decoders go, until the first song brings one. `AT_START_ONCE` is for a function that only one other calls: it may become part of that, which is shorter |
| `START_TABLE` | constants of that code, beside it. What is needed later has to be copied |
| `AT_AGAIN`, `AGAIN_TABLE` | the same, for whoever has just called `player_start_code()`: `parts/start.bin` has it behind the rest, and the system's file does without, so it is not there while the player starts |
| `AT_LIGHT`, `LIGHT_TABLE` | code and constants for the light [at the start](dev/start.md#light-at-the-start) and [at the end](dev/start.md#switching-off): only right after `player_light()`, which reads them |
| `AT_FIGURE`, `FIGURE_VAR` | what draws the [pictures in short lists](dev/design.md), and its variables: only behind `figures()` in `shell/choices.c` |
| `AT_RARE`, `WITH_RARE`, `RARE_TABLE` | what takes a storage into use, and what makes or deletes files and folders, with what only that calls, and its constants: only [from `rare_code()` to `rare_over()`](#parts-read-when-needed) |
| `AT_RIPPLE` | the [rings of light from a socket](dev/design.md#rings-from-a-socket): only after `ripple_code()` in `diskio.c`. None of these functions may call what could read a storage |
| `AT_RADIO` | what the shell only does while the [radio](dev/radio.md#memory-and-time) is on. It lies with that, in the decoder's place: so nothing that is called there may bring a decoder |
| `AT_LIST` | what [reads a folder](dev/large.md#a-folder-on-show) for the list on show: only behind `folder_go()` in `library.c`, which loads it into the drawing buffer |
| `AT_SETTINGS`, `SETTINGS_TABLE` | what reads a theme of the listener's own, and gives a [wallpaper from a photo](dev/photos.md#a-photo-as-the-wallpaper) its name; what writes the places in long recordings. It is read together with `keep.c`, into the drawing buffer, too: only after `settings_code()` |
| `EXTRA` | variables, cleared at the start. Those of `player.c`, `eq.c`, `lyrics.c`, `steps.c` and `videos.c` lie beside `XTRA` (`link.ld`), where no controller reaches them |
| `LOWBSS` | buffers in the main memory, not cleared |
| `XTRA` | the same, where no controller reaches them |
| `AFTER_PICTURE` | variables under the startup picture, for what is read from somewhere once that is gone (below); not cleared |
| `LISTS` | what Music has on show. A program has its variables there, so nobody else may look at it meanwhile |
| `LISTS_END` | the covers, at the end of that |
| `BRIEF` | variables of a program that may be lost [under Now playing](#parts-read-when-needed) |

Five places are given to whole files or to single functions, by their names in `link.ld`:

| | Who may use it |
|---|---|
| `.gap`, 2,048 bytes at `0x204800`, between the tables of the storage driver and its code | variables that only the processor reaches, cleared at the start. No controller may get one of them: not a buffer for the storage, the sound, the display or Bluetooth. The last table is at `0x204400`, and each of them is 1 KB long, also where only its first half says something: over 1 KB the driver makes a check sum, and with a variable in there a good block would pass for a worn one. The storage tests stop if a table gets there, and if the boot program puts one there, the start does without the built-in storage (`tables_beyond()` in `shell/startup.c`) |
| `.tail`, 128 bytes at `0x207f00`, behind the driver and the 1 KB that `nand.c` has there | the same, for those of `audio.c` and `tempo.c`. The 128 bytes that follow are not free: at `0x207fc0` the boot program has the pins by which the chips after the first are selected, and the driver reads them there each time |
| `.edge`, 384 bytes at `0x137c00`, behind the first part of the system | variables, cleared at the start: those of `nand.c`, `keys.c` and `places.c`. This is the main memory, so a controller may get one of them |
| `.fourth`, 6,784 bytes at `0x108580`, behind the variables | functions that are always there: those of `tempo.c` and `places.c`, and with some of its own the shell fills it; what does not fit goes on to the next place. No constants: they lie above `0x120000`, so that a text of the system can be told from one out of a file by its place. And nothing that has to go on during USB recovery, as the computer may send something there: that is at the beginning of `.more` |
| `.fifth`, at `0x118000`, in front of what is marked `EXTRA` | functions that nobody calls but [what is read when it is needed](#parts-read-when-needed): those that read a song's own title and artist, some of FatFs, some of the library and one of the shell. So they need not be there before that, and are a file like all of it: `load_begins()` reads it first, and [without it the system does not go on](dev/start.md#boot-loader). No constants here either. It has as much room as `EXTRA` and `LOWBSS` leave, and 2 KB at the most. `tools/test_parts.py` looks for everybody else who uses one of these functions, by the linker's map |

The drawing buffer (`strip` in `gfx.c`) is free for work that ends before the next picture, if nothing that is called meanwhile draws. What may be
called at any time, such as saving the settings, has to do without it. Only what reads texts does not: playlists and the words of a song
(`lists.h`). So whoever leaves something there from one round of the main loop to the next has to notice every use, by the first word, and to
make it once more: Photos the rows of a picture (`step()` in `photos.c`), the parts for covers what they have read (`coverget.h`).

**Under the startup picture.** The boot program puts that at `0x10a000`: 21,820 bytes, where the buffers of the sound are later. What
these leave, up to the wallpaper at `0x10f600`, is for variables marked `AFTER_PICTURE`. It is free from the line `picture_over();` in
`start()` (`shell/startup.c`) on. That stands right behind the last line that takes the picture from there, to copy it to where the
[light](dev/start.md#light-at-the-start) runs through it. Home already shows words, and the light uncovers Home. So what that needs is read right behind
this line, before the sound begins; the settings are known by then. Nobody clears this memory: the
variables hold pieces of the picture until something is put there. The simulator has them the same way. It stops with an error if somebody uses
them before that line, or the picture after it (`sim/screen_test.py`).

**What only the start needs** is packed in the system's file, 14,404 bytes instead of 18,900 (`tools/mkstart.py`; that tries it, too). What is
packed may repeat what came before, and also code of the first part, which lies right in front of it and is there already. So the place of
the decoders has room for the fourth part of the system, too. That has no file of its own and is packed as well. The very first lines
(`.unpack` in `start.s`) look at the sum of all three, unpack the fourth part to its place behind the variables, and then the rest over what
they have read, all in 20 ms. If the sum is wrong [the player restarts](dev/start.md#boot-loader). The build says how much more would fit: so
many packed bytes of both, and so many unpacked ones of what only the start needs. `parts/start.bin`, which the power menu reads when it
needs that code again, is not packed.

**Sizes**, in bytes (`arm-none-eabi-size -A os/a02os.elf`):

| | Has | Room |
|---|---|---|
| System, first part (`a02os.bin`) | 93,272 | 97,280 |
| What only the start needs, and as it is packed there | 18,900 and 14,404 | 20,196 and 14,626 |
| What `player_start_code()` reads: the same, and what is `AT_AGAIN` (`parts/start.bin`) | 19,128 | 20,480 |
| System, second part (`more.bin`) | 32,756 | 32,768 |
| System, third part (`side.bin`) | 12,284 | 12,288 |
| System, fourth part, and as it is packed in the file of the first | 6,784 and 5,579 | 6,784 |
| System, fifth part (`parts/fifth.bin`), in what the variables behind it leave | 1,800 | 2,048 |
| Variables: `.bss`, and those in `.gap`, `.tail` and `.edge` | 25,876, 2,048, 128 and 356 | 25,984, 2,048, 128 and 384 |
| Boot loader (`stub.bin`), with the original's one inside | 6,256 | 8,192 |
| Its second half alone, as updates bring it (`second.bin`) | 688 | 8,192 |
| Decoders, that of films included | [7,224 to 20,332](dev/decoders.md#the-decoders) | 20,480 |
| Photos: what is always there, what is shared, and the largest of [its nine parts](dev/photos.md#files-and-parts-that-take-turns) | 5,472, 1,024 and 4,096 | 5,632, 1,024 and 4,096 |
| Its part for PNG, which lies over what is shared | 5,112 | 5,120 |
| Books: its pages; and [the shelf](dev/books.md#memory), what is there all the time and the larger of its two parts | 10,720, 5,332 and 5,112 | 10,752, 5,632 and 5,120 |
| EPUB: what is always there, what is shared, and the largest of [its four parts](dev/epub.md#parts-that-take-turns) | 7,064, 5,592 and 11,260 | 7,168, 5,632 and 13,312 |
| [Covers of EPUBs](dev/books.md#covers-of-epubs), with their variables | 20,188 | 20,464 |
| Steps: what all pages need, and the largest of [its five parts](dev/steps.md#memory-and-time) | 6,124 and 4,564 | 6,144 and 4,608 |
| [This player](dev/system.md#memory-and-time), and the pictures of the lists that are read when they are needed | 4,724 and 3,732 | 10,752 and 4,096 |
| Pulse, and [its instrument](dev/pulse.md#memory-and-time) | 10,688 and 18,720 | 10,752 and 20,480 |
| Library (Find music): what is always there, and the largest of [its three parts](dev/library.md#three-parts) | 8,804 and 1,940 | 8,808 and 1,944 |
| The same for [large collections](dev/library.md#large-collections), and the largest of its four parts | 5,632 and 5,032 | 5,632 and 5,120 |
| [Clock, Alarms](dev/clock.md#memory), without their constants, and what rings | 9,464, 10,520 and 10,472 | 10,752 |
| Radio: [the chip and its recordings](dev/radio.md#memory-and-time); of its screens what is always there, and the largest of three parts | 7,128; 6,136 and 4,132 | 7,168; 6,144 and 4,608 |
| Files: [its six programs](dev/files.md#memory), the first with the larger of its two parts | 6,440 to 10,728 | 10,752 |
| Videos: the film that plays; and [the shelf](dev/videos.md#memory), what is there all the time and the larger of its two parts | 10,652, 3,940 and 6,656 | 10,752, 4,096 and 6,656 |
| Recorder: [its list, how it is recorded, and recording](dev/recorder.md#memory) | 10,724, 4,352 and 10,360 | 10,752 |
| [The encoder](dev/mp3enc.md#room-and-time) for recordings | 13,260 | 13,312 |
| [The noise filter](dev/quiet.md#room-and-time) | 2,144 | 2,560 |
| Voices and clips: [the page, and the voices](dev/voice.md#room-and-time) | 10,508 and 9,100 | 10,752 and 9,216 |
| Copy files: [the drives](dev/drives.md#memory) | 10,676 | 10,752 |
| [New versions](dev/start.md#how-one-gets-onto-the-player) | 10,052 | 10,752 |
| Covers: the largest of [six parts](dev/covers.md#parts-that-take-turns) | 8,492 | 9,216 |
| [The second picture of the music](dev/visualizer.md#memory-and-time) | 2,212 | 10,752, with its 8,460 of variables |
| Equalizer | 5,488 | 10,752 |
| [The liquid while it charges](dev/liquid.md#two-files), and what draws it | 10,744 and 4,072 | 10,752 and 4,096 |
| [Liquid](dev/liquid.md#in-more), the program in More | 9,500 | 10,752 |

**Room for more.** What is always there, code, constants, texts and icons, has 128,624 bytes in five blocks. `os/link.ld` fills them so
that what is free is free for every file. `tools/test_parts.py` (`parts` in `tools/test.sh`) fails when less than 800 bytes are left,
and with `--sizes` it says how much each file takes. When this was written 7,048 were free, and the rest was taken by:

| Always there | bytes |
|---|---|
| The shell: Home, More, Settings, the lists of Music, Now Playing, the song's menu, keys, the loop | 31,249 |
| `fs.c`, `capital.c`: FatFs, and its capital letters | 9,894 |
| `library.c`, `lists.c`, `tags.c`: songs, folders and playlists | 9,274 |
| `gfx.c`, `glyphs.c`, `ui.c`, `lcd.c`: drawing | 11,343 |
| `player.c`, `audio.c`, `eq.c`, `chime.c`, `tempo.c`, `places.c`: sound, its speed, places in long recordings | 12,814 |
| `assets.c`: icons and letters | 9,532 |
| `nand.c`, `sd.c`, `diskio.c`: both storages | 14,153 |
| `style.c`, `viz.c`, `covers.c`, `lyrics.c`: themes, visualizer, covers, lyrics | 5,762 |
| `bt.c`, `bt_hw.c`: Bluetooth | 5,257 |
| `settings.c`: keeps the settings | 272 |
| the other 22: switching on and off, USB, steps, alarm, buttons and more | 11,925 |

| What is new | takes of the free bytes |
|---|---|
| Anything in a program or a decoder | none, if there is room in its place |
| A variable | none: variables have places of their own. With a value from the start it takes its size |
| A condition and a call | 16 |
| A text | its letters and one more, only once if it is used twice |
| A row in Settings that switches something on and off | 44; with a message for each 104 |
| An icon | a small one 17 to 37, a large one mostly about 95 |

If more is needed: what only one program or decoder calls can be linked with it, as `.toneapp` in `link.ld` does with `app_sound()`, and
what only the start needs is marked `AT_START` or `START_TABLE`.

The same test says how much is free in each place of variables. It fails when less than 64 bytes are left in one of the three that take
any of them. Then something can move to one of the others, if nobody needs it there who cannot reach it (`hw.h`, and the two tables
above).

Most files are compiled for size (`-Os`). For many of those that need not be fast, `os/smaller.mk` also switches off what makes them longer.
Which options these are cannot be told from the code, so `tools/smaller.py NAME...` tries all of them and writes that table: do that once a
file has grown a lot. What has to be fast has options of its own in `os/Makefile`.

## Parts read when needed

Only one song plays at a time, and only one program is open. So the decoders share one place in memory and the programs
another. What is needed is read from the [firmware image](dev/start.md#the-firmware-image), where all parts are in one file, or from the
[update](dev/start.md#updates) that runs, which has the same form. `load()` finds a part by its name and checks its sum; every block of
the image is stored twice, and the second copy is taken where the first cannot be read. That takes a few milliseconds. What is left of the room
for the part becomes zeros: its own variables lie there, if it has some, and begin like all others.

The parts are linked with the rest of the system, one over the other, and call it directly. The other way round is forbidden, as they may
not be there: the system reaches a decoder only through `song.codec`, and a program through `struct app`. What several parts call and nobody
else is in [the fifth part of the system](#memory), which is read before all of them and stays. `tools/test_parts.py` checks
that by the names in the compiled files, the simulator by taking away the variables of what is not loaded and by a look at each call of
the radio and of what draws the pictures in Settings, and `tools/test_nand.py` loads every part in an emulator with a model of the storage.

**The radio** lies where the decoders do (`player_radio()`), as no song plays while it is on, and its recordings wait in what it leaves of
that place. The shell calls it only from `air_open()` to `air_close()`. Its variables are always there, such as the stations.

**What only the start needs** lies there, too, until the first song brings a decoder or the radio is switched on: `start()` in `shell/startup.c`,
the setup of clocks, display, sound and built-in storage. The [trials of the storage](dev/storage.md#writing-it-safely) lie there too, and run at the very end:
`player_start_code()` reads that part from the image again. [The light](dev/start.md#light-at-the-start) at its end is a part of its own and comes
over the setup of the storage, which has done its work by then. What nobody needs before `player_start_code()` is marked `AT_AGAIN` and takes no room at the start.

**The pictures in short lists** are drawn while the decoders and the wallpaper have their places. So their code goes into the 4 KB in which
the storages read ahead (`disk_lend()`). It stays there until something is read, and `disk_holds()` knows that: then the next picture reads it
once more. The sentences below the lists (`shell/help.c`) come through the same memory.

**What FatFs needs seldom** (`AT_RARE` in `ff.c` and `diskio.c`: it takes a storage into use, and makes and deletes files and folders) comes to the same place
each time it is asked for, behind the first two sectors: until `rare_over()` the storages read ahead just these. That takes about a millisecond. FatFs is in
the middle of its work then, so no song may read on before the part is there (`player_within`); afterwards it may, and if its card has failed and has to be
taken into use anew, it finds the part there. In the simulator each sector that FatFs reads or writes is followed by a look whether nobody has written over it.

**The rings of light from a socket** (`shell/ripple.c`) come to that same place for less than a second. They are less important than all the rest: whoever else needs
it gets it at once, and `ripple_code()` reads them again when the next strip of the display is drawn. `behind` in `diskio.c` says what is there. As long as that is
anything, the storages leave it alone, also when they write something from an address that no controller reaches. In the simulator each of their functions looks at
its beginning and at its end whether all bytes are still there.

**The short messages of the shell**, such as "Card ready", are in a file, too. `SAID("Card ready")` (`shell/shell.h`) is no text but the number of its
first byte there, and has a type of its own, so that the compiler lets nobody have it but `show_toast()`. That reads the message when it shows it, and then it
is translated as all others are. The file follows that of the wallpaper (`tools/image.py`), whose place is known anyway. What says that something cannot be
read has to stay in memory.

**What reads and writes the settings** (`keep.c`, and what looks into the folder `Style`) is only there while it does. It comes to where all pictures are made
(`strip` in `gfx.h`), as nothing is drawn meanwhile: when a storage has come, and whenever something is saved, which takes a millisecond or two longer that
way. Should it ever be unreadable at the start, the player is as new until it is switched on again, and everything that was saved stays as it is. Later,
the next change is saved together with the one before. In the simulator the same bytes are there while it runs, and `sim_strip()` looks whether they still are at the end. To the same place come what [opens a book](dev/books.md), what [sets the clock](dev/clock.md#memory), and
what [begins and ends the drives](dev/drives.md#memory).

**A program** lies where the wallpaper was, and its variables over what Music has on show; both come back when it ends.
[Covers](dev/covers.md) are made by parts at the same place. Started from memory (`nocturne start`, `tools/player.py run`) the system has
no built-in storage, as the boot program did not set it up, and so no firmware image to read parts from: it has no programs, no radio, no
cards and no decoders, and shows only Latin letters. So this is a tool for developers, and no way to get to know Nocturne.

**Under Now playing** six programs stay open: the Library, Files, the Recorder, Liquid and the shelves of Videos and Books (`beside()` in
`shell/programs.c`). **Back** leads to the page and the row they came from. Now playing and the menu of the song look the same there as
everywhere else, and for that the wallpaper and the parts that make the cover need the room of the program's code. So the program steps
aside (`app_aside()`): its code goes, its variables stay. When it is to be seen again, or has something to do, `app_again()` reads the code
once more, in 10 to 30 ms, and the program gets `KEY_AGAIN` first: its own parts are not there any more. The cover of the song lies on the
last 1,440 bytes of the variables. So a program may only have there what it needs no longer than one of its functions runs (`BRIEF`), or
what it can read again: after a cover has been there it gets `KEY_ANEW` instead. The linker refuses more variables than can stay. What the
Library has left to do it says in `app_works`. While it is in memory for that, the wallpaper comes from the firmware image, as it does
beside the parts for covers. And no program opens Now playing itself, as its code would be gone when it goes on: it sets `np_open` in `key()`, and the shell
draws that page as soon as `key()` is over (`ui_key()`).

**Nobody may call what writes over them.** That holds for every part, and for all that leads to `load()` with the same place, or draws there. `tools/test_parts.py`
follows the calls in the finished system. Where a part calls such a function all the same, `LEADS_ON` there has the reason why nothing of the caller is lost.
The simulator stops when a function of a program goes on after something else was written over that program (`code_goes()` in `sim.c`). One that only
waits there until the player is off does no harm.

**A new program** needs a `struct app` (`app.h`: open, draw, a key, a tick, close), a name in `enum { APP_... }`, its icon and word in
`more_row()` of `shell/programs.c`, its place in `os/link.ld`, and its name in `os/Makefile`, `sim/Makefile`, `tools/image.py` and
`tools/test_parts.py`. What it needs to go on has to be saved at once, as an alarm or an empty battery may end it at any moment.

**A new kind of song:** see [there](dev/decoders.md#a-new-kind-of-file).

## Where the rest is

| | |
|---|---|
| [Songs](dev/decoders.md) | the way of a song, all decoders, titles, speed. Also [Ogg Vorbis](dev/ogg.md), [Windows Media Audio](dev/wma.md), [Monkey's Audio](dev/ape.md) |
| [Speed, places](dev/tempo.md) | faster and slower with the same pitch, a part over and over, where long recordings go on |
| [Playlists, favorites, lyrics](dev/lists.md) | lists of any length without memory for them; playing songs from anywhere one after another |
| [Library](dev/library.md) | Find music: all songs by their names, in 14 KB of memory, however many there are; tags; the search |
| [Ways through Music and values](dev/ways.md) | the bar below the folders, tiles or a list, from letter to letter, what the names of songs have in common, up and down in a row with a value |
| [Covers](dev/covers.md) | pictures for folders and songs, from files and from inside songs, in memory that others leave free for a moment |
| [Sound](dev/sound.md) | the queue, volume and its limit, headphones or speaker, equalizer, the player's own sounds |
| [The picture of the music](dev/visualizer.md) | its two looks: how sound becomes light over time and pitch, in how much time and memory |
| [Bluetooth](dev/bluetooth.md) | the module, its messages, connections |
| [FM radio](dev/radio.md) | search, names and texts, the list of stations, recording |
| [Recorder](dev/recorder.md), [encoder](dev/mp3enc.md), [noise filter](dev/quiet.md) | the list and the wave; from the microphone to the card; how MP3 is made; how noise goes |
| [Voices and clips](dev/voice.md) | how a voice becomes another one, and a part of a song a recording |
| [Clock and alarms](dev/clock.md) | the clock's registers, the rules of the alarms, ringing, drawing |
| [Steps](dev/steps.md) | the motion sensor, what is a step and what is not, how far off it is, the file |
| [Pulse](dev/pulse.md) | a synthesizer in whole numbers: rhythm, voices, hall; the picture; what it takes |
| [Books](dev/books.md) | pages, chapters, what is remembered, the converter |
| [EPUB](dev/epub.md) | how the player makes a text of it: chapters, notes, 36 KB of program in turns, memory that songs leave |
| [Photos](dev/photos.md) | JPEG, PNG, BMP and GIF, the picture in 9.6 KB, a program in parts, memory that a song leaves |
| [Videos](dev/videos.md) | AVI and AMV, pictures that keep up with the sound, the converter |
| [Files](dev/files.md) | copying and new names that survive a cut, typing with eight buttons, formatting a card, six programs in a row |
| [Menus](dev/design.md) | measures, tiles, light and movement, the question before anything is lost, icons, a new setting; the pictures of this documentation |
| [The liquid](dev/liquid.md) | drops and a grid, how they become one shining body, which way the motion sensor points |
| [Themes](dev/themes.md) | nine colors by one rule, the wallpaper and the startup picture in them, a new theme |
| [System](dev/system.md) | how the player is right now, and what leads out of Nocturne |
| [Languages](dev/langs.md) | the menus in 31 languages: correcting a translation, a new text, a new language |
| [Names in every script](dev/text.md) | where letters come from, how a text is drawn |
| [Large cards](dev/large.md) | 200,000 songs: a card to try with, what takes how long, a song that goes on while FatFs is at work |
| [Storage and settings](dev/storage.md) | the card, writing the flash safely, what the player remembers |
| [Starting](dev/start.md) | boot loader, firmware image, switching off, USB recovery, the startup picture |
| [Safety net](dev/net.md) | a way to USB recovery that no damage in the storage can take away |
| [Damaged tables](dev/mend.md) | what the storage's tables are like when nothing starts any more, read without the maker's drivers |
| [Installing](dev/installer.md) | which players, the order of work, what is kept on the computer, players that are not finished |
| [USB](dev/usb.md) | what a computer sees of the running player; what the controller does |
| [The player as a drive](dev/drives.md) | songs from a computer: the storages over the cable, also for programs |
| [Automatic tests](dev/ci.md) | what GitHub tests with every push, tools that are the same for everybody, builds that anybody can repeat, releases |
| [Onto the player](dev/send.md) | `nocturne add`: films, songs, photos, books and playlists of every kind, made ready and copied whole or not at all, to whatever drive there is; the lists for Find music |

## Tests

```sh
tools/test.sh              # everything, side by side; says what a test needs that is missing
tools/test.sh menu gap     # some of it
tools/test.sh @sound       # one of the groups that stand at its top
python3 sim/kept_test.py   # or one by itself
```

Each test in `sim/` first builds the programs that it runs, so what it says is never about an older player.

| Test | |
|---|---|
| `menu`, `design` | opens every screen and chooses every entry, with and without music; both storages, cards put in and pulled out; movement; every screen in every theme |
| `themes` | the startup picture in every theme, compared with the one for the boot area; the page Style with whatever may come in between, while songs play; own colors, with their card and without it |
| `redraw`, `screen` | a partly redrawn picture equals a new one; what is shown in rare moments |
| `space` | more than 220 screens [leave no room unused](dev/design.md#tests), and show buttons by their signs |
| `light` | [the light at the start](dev/start.md#light-at-the-start), from the maker's picture to Home |
| `looks` | [the question](dev/design.md#the-question) before anything is lost, from everywhere, with whatever may come in between; the sentences below short lists; the light that goes out |
| `text` | names in every script, compared with Unicode's rules |
| `gap` | the sound never runs out: slow cards, slow drawing, large folders, every kind of song |
| `knock` | the [card loses its contact](dev/decoders.md) for a moment, mostly around a change of songs: nothing of the music is missing, and it goes on by itself |
| `seam` | [one song joins the other](dev/decoders.md#one-song-after-the-other), sample by sample, whatever is pressed, drawn or broken at that moment |
| `monkey`, `fuzz` | random buttons while anything happens; thousands of damaged songs |
| `codec`, `wma`, `ogg` | every kind of song compared with ffmpeg, going to a time, damage |
| `ways` | [Play held](dev/design.md#play-held), [a button that is down while another page comes](dev/design.md#a-button-and-its-page), headphones after switching on, and what counts as music |
| `tone` | the equalizer and the volume limit |
| `order` | which song follows which, with every shuffle and repeat |
| `bt`, `radio`, `stations`, `tape` | every way a connection or a station can come and go; the radio's list and recordings |
| `clock`, `clockown` | the clock, its timer and stopwatch, with a card and without one |
| `alarms` | every rule of the alarms on both storages; songs that cannot be played, slow cards; nobody there; two at once; a film, a recording, the radio, copying in between; no gap in a song; the power lost after every sector; random keys |
| `steps` | how well made-up walks are counted, and that nothing is where nobody walks; days, midnight, a clock that is set, damaged files |
| `lists`, `lyrics` | playlists, favorites and lyrics against a second reader; damaged ones; the power lost after every sector of a change |
| `tempo`, `places` | [other speeds](dev/tempo.md#tests): the pitch stays and nothing clicks; long recordings go on where they were left, whatever has happened to them |
| `view` | the [second look](dev/visualizer.md) of the music on Now playing: it shows what is heard, and nothing around it changes |
| `system`, `about` | [Settings, System](dev/system.md#tests): what it says is true, and it costs a song nothing; how long drawing takes (needs `unicorn`) |
| `library`, `names` | what the Library finds in collections of 0 to 8,000 songs; tags as programs write them, whole and damaged |
| `large`, `findmusic` | the same with its tables on the card: each byte compared with what a computer makes; the power lost at any write; songs that come and go; a second reader of all tags in Python |
| `photos` | every kind of picture against the exact mean of its pixels; the program with damaged files and storages; how long a photo takes |
| `books`, `convert` | pages compared with a second program; the converter |
| `epub` | [EPUB](dev/epub.md#tests) on the player: books whole, damaged and cut off; reads that fail, a full storage, the power lost; beside a song |
| `jacket`, `bookcover` | [the covers of EPUBs](dev/books.md#covers-of-epubs) that the player makes: every kind of JPEG and PNG, wherever a book says which one it is; cards that are full, locked or pulled out, the power lost; and the program as the processor runs it, in an emulator (needs `unicorn`) |
| `videos` | every picture and sample against ffmpeg, both at the same time; the converter |
| `files` | copying, moving and deleting, cut off after any write; formatting |
| `rename` | [new names](dev/files.md#new-names), cut off after any write: what is refused, the lists and places that follow, recordings |
| `memo` | a recording has every sample, also with a card that needs half a second for a write |
| `encoder` | the encoder for recordings: two decoders read what it makes, and how near that is to what went in |
| `quiet` | the noise filter of the Recorder: how much of a noise it takes away, and how near the rest is to the voice |
| `voice` | [other voices](dev/voice.md#how-good-they-are): pitch, mouth, loudness, rooms, and that no joint can be heard |
| `voices` | [voices and clips](dev/voice.md#tests): what is heard is what is saved, to the sample, from every kind of song; the power lost at every single write; full, locked and failing cards |
| `pulse` | [the instrument](dev/pulse.md#tests): every voice, button and pattern, its file, its recordings |
| `memos` | the Recorder's list: order, playing, marks; quality, place and noise filter; deleting, with the power lost at every single write; damaged folders |
| `lang` | every screen in one language of each script: each text has room, none covers another one, none is left in English |
| `aside` | Now playing and the menu of its song, to the pixel the same from Music, the Library, Files and the Recorder; and back to the same row, whatever has happened meanwhile |
| `onebutton` | one and the same button again and again, or two in turn, as in a pocket, from every screen and message: nothing gets lost, and Back leads home |
| `ripple` | [rings of light](dev/design.md#rings-from-a-socket) when something is plugged in or out: on every kind of page, beside a song, with a contact that bounces, and what they must not disturb |
| `longest` | names of 255 letters in folders as deep as there can be, in every program that reads files |
| `art` | [covers](dev/covers.md#tests): pictures and songs of all kinds, whole and damaged; whose memory they are made in; the power lost at every write |
| `around` | [what follows a song](dev/large.md#what-follows-a-song) and its number, with Next, Previous and deleting at any moment |
| `folders` | the next folder after the last song of one, in random trees on both storages |
| `card`, `size` | cards that fail now and then, are full or read only; every size and format from 1 GB to 2 TB |
| `big` | [what a listener waits for](dev/large.md#what-a-listener-waits-for) with 16,000 songs, or with `FULL=1` 200,000, and that the sound has no gap meanwhile |
| `volume` | our FatFs on [file systems of every kind](dev/large.md#tests), while songs read on in the middle of its work |
| `twins` | [what the built-in storage has twice](dev/storage.md#two-storages), when one of both cannot be read |
| `closed` | [the built-in storage takes nothing more](dev/store.md#what-the-listener-reads): every place that says so, in every state it can be in |
| `weak` | everything that is [remembered](dev/storage.md#what-the-player-remembers) is there after an empty battery, also while the built-in storage takes nothing, and with cards that come and go |
| `kept`, `record`, `cut` | settings; the health record; power lost after every single sector written |
| `host` | parts with a model of their hardware: jack and buttons with bouncing contacts, sound queue, radio, Bluetooth module, disk layer, card, display, drawing, USB and the drives |
| `parts` | nothing calls what may not be in memory |
| `motion` | the step counter on a model of the sensor's wires, in an emulator (needs `unicorn`): what it costs, and what `tools/player.py motion` fetches |
| `flash` | an installation on a made-up player, interrupted at every step |
| `kinds` | made-up players of every kind end up with exactly the same system, and can go back to what they came with; what `nocturne check` says |
| `startup` | [the boot area](dev/installer.md#the-boot-area) of a made-up player: one copy that can start it is always whole |
| `arm` | USB recovery, the installer's time limit, the safety net, the copying of memory and the draft of an EPUB on an emulated Cortex-M4 (needs `qemu-system-arm`) |
| `net` | the [safety net](dev/net.md#tests): its first instructions, and what a start is for (needs `unicorn`). With the player's own firmware, `ORIGINAL=` and `RECORD=`, also whole starts on a model of the player, with every fault of the storage that is known |
| `mend` | [the tables of the storage](dev/mend.md#tests), read from outside: pages of every kind (needs `unicorn`). With `BOOTRECORD=` and the maker's parts, also whole runs on damaged storages |
| `chips` | the storage chips of our model against what was measured on a real player |
| `remedy` | [their repair](dev/mend.md#tests): what the program on the player refuses to do (needs `unicorn`). With `BOOTRECORD=` and the maker's parts, also storages worn and cut off in every way, repaired with the cable coming off and the power going away |
| `power`, `start`, `panel`, `page`, `shot` | switching off, the first lines of the system, the installer's programs, the picture of a real screen, in an emulator (needs `unicorn`) |
| `usb` | [a computer at the cable](dev/usb.md#tests), in the simulator: it looks into the player, presses buttons, wants it in USB recovery |
| `drive` | [songs copied over the cable](dev/drives.md#tests), in the simulator: cable pulled out, asleep, ejected, with an alarm |
| `claim` | [a computer that was cut off in the middle](dev/drives.md#cut-off-in-the-middle): what its names lead to is taken from then on, on 1,400 storages of every kind |
| `send` | [`nocturne add`](dev/send.md#tests): twenty kinds of videos made, added, and played by the simulator; ended at any moment; drives that are full, gone, locked or worn out |
| `live`, `drives`, `usbtest` | the finished system at a model of the controller, in an emulator (needs `unicorn`): what a computer sees while it runs, its drives, and the program that tries the controller |
| `memotest` | the same with a microphone and [`tools/memotest.py`](dev/recorder.md#a-memo-of-two-minutes): a memo is recorded, played, copied, compared and deleted again (needs `numpy`, too) |
| `release` | [`tools/release.sh`](dev/ci.md#a-release) in a small repository, with made-up runs on GitHub: what it takes for tested, what it tests itself, and that it says what it could not |
| `version` | [updates](dev/start.md#how-one-gets-onto-the-player) from a file, in the simulator: asked, refused, damaged, interrupted, taken back, in a folder or under another name |
| `boot`, `update`, `writer`, `nand`, `fast`, `store` | the boot loader, [updates](dev/start.md#updates) and the storage code in the same emulator. They also need the player's own firmware: `ORIGINAL=` the image, `BOOTRECORD=` the unpacked boot program |

The tests need `ffmpeg`, `mkfs.fat`, `mkfs.exfat`, `sfdisk` and `mcopy`. What each checks in detail stands in the pages above.

## Simulator

`sim/` runs the real interface, player, file system and Bluetooth driver on a PC, with memory checks on. Only the hardware
drivers are replaced. Drawing, decoding and card work take about as long as on the player.

```sh
make -C sim
export ASAN_OPTIONS=detect_leaks=0
sim/sim card.img put song.mp3 /Music/Album/song.mp3
sim/sim card.img "wait:3500,next,play,wait:2000,shot:bluetooth.ppm"
```

- **Buttons:** `next prev m down back play power volup voldn fwd rwd`; `hold` and `long` are Play held; `playflag:MS` holds the button
  itself; `ladder:N` holds a button or plugs headphones in, as the hardware reports them. `playflag:MS@LATER` and `ladder:N:MS@LATER` do it
  so long from now, whatever the player is doing then: two buttons at once.
- **Time and pictures:** `wait:MS`, `shot:FILE.ppm`, `film:NAME:MS:N`, `state`.
- **Checks:** `expect:WHAT` and `gaps:N` stop with an error unless it is so; `until:WHAT` waits for that, and `unless:WHAT` leaves out the
  next step if it is so. `expect:app=N` is the program that is open, by its number in `app.h`. After `gaps:new` gaps are counted anew. `away:N` stops if the
  player was kept from its own work for more than N ms. Music from the speaker that nobody asked for always does.
- **Trouble:** `cardout`, `cardin`, `cardstuck` (it answers but never gets ready), `knock:MS` (no contact for so long), `card:IMAGE`, `readonly:1`, `err:N`, `badsector:N`; `btdrop`
  (connection lost), `btaway:1` (out of reach until `btaway:0`), `btcall` (headphones connect by themselves), `btblank` (the module has
  forgotten everybody), `btreset`, `btmute:1`, `btloss:PERCENT`, `btnoise:PERCENT`; `fm:gone`, `fm:back`; `usb:1` (the cable);
  `stress:SECONDS:SEED`, `rand:N`.
- **A computer at the cable:** `pc:in`. `pc:next` and so on: it presses that button; `pc:go`: it wants the player in USB recovery;
  `pc:show`: its drives, `pc:done`: they may go. `pc:card=IMAGE`, `pc:own=IMAGE`: it makes that drive equal to the image. The rest is in
  `sim/pcdisk.c`.
- **Steps:** with `WALK=1` there is a motion sensor. `walk:112`: somebody makes 112 steps a minute with it, `walk:0`: stands still
  ([more](dev/steps.md#tests)). `hold:30`: the player is turned by 30 degrees, and [pages turn with
  it](dev/videos.md#turning-with-the-player); `hold:flat`: it lies on its back; `shake:MS`.

`BUILTIN=` is the image of the player's own storage, `CLOCK=` what time it is, `SYSTEM=` the firmware image for letters of other scripts.
The head of `sim/sim.c` lists the rest, and the variables that make the pretend player slower or odd. `FILES=1` tells each file and folder that is opened and
how long that took, `GAPLOG=1` tells what the
time before each gap in the sound went to, and where the program was. Use `none` instead of an image for "no card".

## On a real player

`tools/player.py` works over USB. While Nocturne runs, with the cable in, whatever it is doing:

- `state` shows which version runs and why, and where it is, and `report` how it has been.
- `key KEY...` presses its buttons.
- `peek ADDR [N]` reads its memory. Registers of the chip are only reached by a program on the player: `Registers` in `tools/screen.py`.
- `load [SECONDS]` measures how much its processor has to do.
- `recover` sends it to USB recovery. Somebody at the player can say no to that, but not to `recover --now`.
- `drives` lets it [show its storages to the computer](dev/drives.md#for-programs-on-the-computer), and `drives off` ends that.

The others need USB recovery, and lead there by themselves:

- `report` there shows how the last run ended, and where it was if it crashed or hung.
- `try STEP...` starts what the player starts by itself, presses the buttons given, returns to USB recovery and reports; nobody has to touch
  the player. `run STEP...` does the same with the build in `os/`, without installing it: then there are
  [no programs, and no song plays](#parts-read-when-needed).
- `poke ADDR VALUE` changes memory.
- `motion` fetches [two minutes of what the motion sensor felt](dev/steps.md#recording-a-real-walk) while somebody walked with the player.
- `tools/shot.py -s 4 OUT.png` is a picture of what is on its screen, read out of the display itself: after `try` the last screen of that
  run.

A run that goes wrong comes back to USB recovery by itself. Six more tools test one thing each:

| | |
|---|---|
| `tools/livetest.py` | [the running system](dev/usb.md#tests): everything a computer may do with it |
| `tools/drivetest.py` | [the drives](dev/drives.md#on-a-real-player) of an installed Nocturne |
| `tools/memotest.py` | [the microphone](dev/recorder.md#a-memo-of-two-minutes), and what becomes of a recording |
| `tools/usbtest.py` | [the USB controller](dev/usb.md#the-controller) itself, and how fast it is |
| `tools/try_net.py` | [the safety net](dev/net.md#on-a-real-player), from memory before it is written to a player, and from the storage after that |
| `tools/try_mend.py` | [what every repair relies on](dev/mend.md#on-a-real-player): a block of songs is copied into an empty one, compared, and that one emptied again |

## Releasing

Set the version in `VERSION`, name the top section of `CHANGELOG.md` after it (`## X.Y.Z`), say in `os/news.txt` in three short lines what is
new, and commit. `tools/release.sh --dry-run` packs that commit and tests the package; try it on a real player. `tools/release.sh` pushes it
with a tag, GitHub builds it once more, and `tools/release.sh --publish` makes it public: from then on everybody gets it with the next
`nocturne install`, or from the file [for the player itself](dev/start.md#updates) that lies beside the package.
[All steps](dev/ci.md#a-release)
