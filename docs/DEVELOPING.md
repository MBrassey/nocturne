# Developing

- [Build](#build) · [How it works](#how-it-works) · [Five things about this chip](#five-things-about-this-chip) · [Memory](#memory) ·
  [Parts read when needed](#parts-read-when-needed) · [Where the rest is](#where-the-rest-is)
- [Tests](#tests) · [Simulator](#simulator) · [On a real player](#on-a-real-player) · [Releasing](#releasing)
- [HARDWARE.md](HARDWARE.md): the chip, the pins, how the player starts. [MANUAL.md](MANUAL.md): what each screen and button does

## Build

The simplest way needs only `docker`: `tools/container.sh make -C os all` builds with
[the same tools for everybody](dev/ci.md#the-same-tools-for-everybody). Another compiler may make the system a few bytes too large.

Without it you need `arm-none-eabi-gcc`, `make`, a C compiler for the PC with its sanitizers, and Python 3 with Pillow and the Noto Sans
fonts for the artwork.

```sh
python3 tools/mkart.py && python3 tools/mkassets.py   # only after changing pictures, themes, icons or fonts
make -C os all
python3 tools/nocturne.py start                       # runs your build on a player in USB recovery, without installing it
```

| Result | |
|---|---|
| `os/a02os.bin`, `os/more.bin`, `os/side.bin` | the system, in three parts |
| `os/parts/*.bin` | what the system reads when it is needed: decoders and programs |
| `os/boot/stub.bin` | the boot loader |
| `os/boot/panel.bin`, `os/boot/page.bin` | the installer's programs on the player |

`assets/boot.png` and `assets/wallpaper.png` are the built-in pictures. They are painted in the color of the theme Purple, and `mkart.py`
gives them those of [every theme](dev/themes.md#the-pictures). If the startup picture is damaged, a new moon is drawn instead.

## How it works

One program in one loop: no threads, no heap, all memory laid out when it is built. The main loop is at the end of `main.c`: buttons,
the clock, Bluetooth, the song, the storages, the picture, and again.

**Whatever takes longer than 20 ms calls `wdt_feed()` (`feed.c`) in between.** That feeds the watchdog, keeps the sound going, takes over
what the microphone heard, looks at the headphone jack, answers a computer at the cable, and restarts the player when Back is held for 8
seconds. So music plays on during any work, and nothing can hang for good.

**Whoever reads files calls `player_fill()` between two of them**, so that the song can read on. It is not called from `wdt_feed()`,
as no two reads may overlap.
A file that grows beside a song is written with `write_well()` (player.c): sector by sector, and before each the song reads as much as it
has room for. FatFs alone writes the file, both copies of the card's table and the folder in one go, and that takes some cards longer than
the 0.2 seconds a song has in memory.

A picture is drawn in strips of 20 rows (`gfx.c`): the function of a screen (`scene_...`) draws all of it each time, and only what falls
into the strip counts. So nothing flickers, everything can be half transparent, and there is no need for 40 KB of memory for a whole
picture. A partly redrawn picture has to equal a new one: the simulator compares them.

| Files in `os/src` | |
|---|---|
| **The menus** | |
| `main.c` | the main loop, the screens, and what the buttons do on them |
| `library.c`, `shuffle.h` | folders of both storages, the order of play |
| `covers.c`; `cover*.c` | covers: drawing them; finding and making them |
| `lists.c`, `lyrics.c` | playlists and favorites; the words to a song |
| `ui.c`, `gfx.c`, `viz.c` | rows and the title line; shapes and text; the visualizer |
| `glyphs.c`, `assets.c` | letters of all scripts; icons and fonts, packed |
| `style.c` | themes and own pictures |
| `settings.c`, `kept.h` | what is remembered; the part of it that also a program before the system can read |
| `startup.h` | the startup picture in all themes, as it lies in a file |
| `powermenu.c` | the power menu, and how everything ends |
| `help.h` | the sentences that say what a row of Settings does, or why a page is empty: a part read when needed |
| **Sound** | |
| `player.c`, `codec.h` | plays a song: reads ahead, feeds the sound queue, winds |
| `mp3.c`, `mp2.c`, `flac.c`, `aac.c`, `m4a.c`, `vorbis.c`, `wma.c`, `ape.c`, `wav.c` | one kind of file each |
| `tags.c` | titles and artists |
| `eq.c` | equalizer; halving of high rates |
| `audio.c` | the sound output and its queue |
| `chime.c` | the player's own sounds, a small synthesizer |
| `route.c`, `guard.c` | headphones or speaker: the rules, the hardware |
| **Radio** | |
| `bt.c`, `bt_hw.c` | Bluetooth |
| `radio.c`, `radio_hw.c`, `tapes.c` | FM radio; its recordings |
| `wires.c` | the two wires that the radio's chip and the motion sensor share |
| **Programs** | |
| `app.c`, `load.c` | open and close programs; read parts of the system when they are needed |
| `libapp.c` with `lib*.h`; `fs.c` | Find music, here called the Library; opens files straight from a folder's entry |
| `photos.c` with `photo_*.h` and `jpeg*.h` | Photos |
| `books.c`, `toneapp.c`, `radioapp.c` | Books, Equalizer, the radio's screens |
| `clockapp.c` with `figures.h` and `ringing.h` | Clock |
| `steps.c`; `stepsapp.c` with `neon.h` | Steps: what counts all the time; its pages |
| `videos.c`, `avi.h`, `mjpeg.c` | Videos: the program, the file, the pictures |
| `files.c`, `fileask.c`, `filejob.c`, `card.c` with `file*.h` | Files: the lists; questions; copying and deleting; checking and formatting a card |
| `alarm.c` | what of the Clock is always there |
| `memos.c`; `recapp.c`, `recorder.c`, `adc.c` | Recorder: its list; the screen while it records, from the microphone to a file, the sound input |
| `chain.h`, `place.h` | long recordings in the player's own storage |
| `usbapp.c`, `usbdisk.c`, `usbalarm.c` | Copy files: what is on show; the player's drives; an alarm that rings meanwhile |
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
  functions, takes the call for an error and removes the code behind it. See `brec_read()` in `os/boot/stub.c`.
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
| `0x10a000` | sound buffers, before that the startup picture |
| `0x10f600` | the wallpaper, or a program |
| `0x112000` | stack, 24 KB; the MP3 decoder needs 17 KB of it |
| `0x118000` | the maker's USB loader while it runs; with `nocturne start` the second part of the system arrives here, and the third at `0x112000`. Later variables, sound of the recorder and the radio, read-ahead |
| `0x120000` | the system, first part |
| `0x12b000` | the decoder in use, or the radio |
| `0x130000` | one word: asks the boot program for USB recovery |
| `0x130010` | more of the first part |
| `0x137da0` | survives a restart: what starts leave to each other for the [safety net](dev/net.md) |
| `0x137dc0` | survives a restart: the day and the wishes of the step counter |
| `0x137e00` | survives a restart: health record of this run and the last one, list of a test, notes to the boot loader |
| `0x158000` | more variables, among them what Music has on show, or the variables of a program |
| `0x200000` | the third part of the system (12 KB); then the tables of the storage driver, and its code |
| `0x300000` | the second part of the system |

DMA channels: 1 display, 2 sound output, 3 built-in storage, 4 card, 5 microphone and radio, 8 and 9 Bluetooth.

Where something goes can be said in the code (`hw.h`):

| | |
|---|---|
| `AT_START` | code that only the start needs. It lies where the decoders go, until the first song brings one |
| `START_TABLE` | constants of that code, beside it. What is needed later has to be copied |
| `EXTRA` | variables, cleared at the start |
| `LOWBSS` | buffers in the main memory, not cleared |
| `XTRA` | the same, where no controller reaches them |
| `LISTS` | what Music has on show. A program has its variables there, so nobody else may look at it meanwhile |
| `LISTS_END` | the covers, at the end of that |
| `BRIEF` | variables of a program that may be lost [under Now playing](#parts-read-when-needed) |

**Sizes**, in bytes (`arm-none-eabi-size -A os/a02os.elf`):

| | Has | Room |
|---|---|---|
| System, first part (`a02os.bin`), with what only the start needs (17,944) | 94,424 | 97,792 |
| System, second part (`more.bin`) | 32,724 | 32,768 |
| System, third part (`side.bin`) | 12,184 | 12,288 |
| Boot loader (`stub.bin`), with the original's one inside | 4,864 | |
| Decoders, that of films included | [7,224 to 20,332](dev/decoders.md#the-decoders) | 20,480 |
| Photos: what is always there, and the largest of [its six parts](dev/photos.md#files-and-parts-that-take-turns) | 6,588 and 4,088 | 6,656 and 4,096 |
| Books | 10,712 | 10,752 |
| Steps | 9,800 | 10,752 |
| Library (Find music): what is always there, and the largest of [its three parts](dev/library.md#three-parts) | 8,752 and 1,940 | 8,808 and 1,944 |
| Clock | 10,752 | 10,752 |
| Radio: [the chip and its recordings](dev/radio.md#memory-and-time), and its screens | 5,936 and 10,592 | 6,144 and 10,752 |
| Files: [its four programs](dev/files.md#memory), the first with the larger of its two parts | 6,804 to 10,688 | 10,752 |
| Videos | 10,580 | 10,752 |
| Recorder: [its list, and recording](dev/recorder.md#memory) | 9,192 and 9,212 | 10,752 |
| Copy files: [the drives](dev/drives.md#memory) | 10,704 | 10,752 |
| Covers: the largest of [seven parts](dev/covers.md#parts-that-take-turns) | 8,412 | 9,216 |
| Equalizer | 5,404 | 10,752 |

**Room for more.** What is always there, code, constants, texts and icons, has 122,288 bytes in four blocks. `os/link.ld` fills them so
that what is free is free for every file. `tools/test_parts.py` (`parts` in `tools/test.sh`) fails when less than 2,000 bytes are left,
and with `--sizes` it says how much each file takes. When this was written 3,596 were free, and the rest was taken by:

| Always there | bytes |
|---|---|
| `main.c`: Home, More, Settings, the lists of Music, Now Playing, the song's menu, keys, the loop | 29,764 |
| `fs.c`, `capital.c`: FatFs, and its capital letters | 12,281 |
| `library.c`, `lists.c`, `tags.c`: songs, folders and playlists | 11,159 |
| `gfx.c`, `glyphs.c`, `ui.c`, `lcd.c`: drawing | 10,632 |
| `player.c`, `audio.c`, `eq.c`, `chime.c`: sound | 9,766 |
| `assets.c`: icons and letters | 9,340 |
| `nand.c`, `sd.c`, `diskio.c`: both storages | 10,525 |
| `style.c`, `viz.c`, `covers.c`, `lyrics.c`: themes, visualizer, covers, lyrics | 6,552 |
| `bt.c`, `bt_hw.c`: Bluetooth | 5,667 |
| `settings.c`: keeps the settings | 2,430 |
| the other 20: switching on and off, USB, steps, alarm, buttons and more | 10,343 |

| What is new | takes of the free bytes |
|---|---|
| Anything in a program or a decoder | none, if there is room in its place |
| A variable | none: variables have places of their own, which are nearly full. With a value from the start it takes its size |
| A condition and a call | 16 |
| A text | its letters and one more, only once if it is used twice |
| A row in Settings that switches something on and off | 44; with a message for each 104 |
| An icon | a small one 17 to 37, a large one mostly about 95 |

If more is needed: what only one program or decoder calls can be linked with it, as `.toneapp` in `link.ld` does with `app_sound()`, and
what only the start needs is marked `AT_START` or `START_TABLE`.

Most files are compiled for size (`-Os`). For many of those that are always there and need not be fast, `os/Makefile` also turns off
optimizations that make them longer. Which ones was found by trying one after the other.

## Parts read when needed

Only one song plays at a time, and only one program is open. So the decoders share one place in memory and the programs
another. What is needed is read from the firmware image, where each part is a file beside the system itself
(`tools/image.py`). `load()` finds it by its name and checks its sum; every block of the image is stored twice, and the
second copy is taken where the first cannot be read. That takes a few milliseconds.

The parts are linked with the rest of the system, one over the other, and call it directly. The other way round is forbidden, as they may
not be there: the system reaches a decoder only through `song.codec`, and a program through `struct app`. `tools/test_parts.py` checks
that by the names in the compiled files, the simulator by taking away the variables of what is not loaded and by a look at each call of
the radio, and `tools/test_nand.py` loads every part in an emulator with a model of the storage.

**The radio** lies where the decoders do (`player_radio()`), as no song plays while it is on, and its recordings wait in what it leaves of
that place. `main.c` calls it only from `air_open()` to `air_close()`. Its variables are always there, such as the stations.

**What only the start needs** lies there, too, until the first song brings a decoder or the radio is switched on: `start()` in `main.c`,
the setup of clocks, display, sound and built-in storage. The [trials of the storage](dev/storage.md#writing-it-safely) lie there too, and run at the very end:
`player_start_code()` reads that part from the image again.

**A program** lies where the wallpaper was, and its variables over what Music has on show; both come back when it ends.
[Covers](dev/covers.md) are made by parts at the same place. Started from memory (`nocturne start`, `tools/player.py run`) the system has
no built-in storage, as the boot program did not set it up, and so no firmware image to read parts from: it has no programs, no radio and
no decoders, and shows only Latin letters. So this is a tool for developers, and no way to get to know Nocturne.

**Under Now playing** three programs stay open: the Library, Files and the Recorder (`beside()` in `main.c`). **Back** leads to the page
and the row they came from. Now playing and the menu of the song look the same there as everywhere else, and for that the wallpaper and
the parts that make the cover need the room of the program's code. So the program steps aside (`app_aside()`): its code goes, its variables
stay. When it is to be seen again, or has something to do, `app_again()` reads the code once more, in 10 to 30 ms, and the program gets
`KEY_AGAIN` first: its own parts are not there any more. The cover of the song lies on the last 1,440 bytes of the variables. So a program
may only have there what it needs no longer than one of its functions runs (`BRIEF`), or what it can read again: after a cover has been
there it gets `KEY_ANEW` instead. The linker refuses more variables than can stay. What the Library has left to do it says in `app_works`.
While it is in memory for that, the wallpaper comes from the firmware image, as it does beside the parts for covers.

**A new program** needs a `struct app` (`app.h`: open, draw, a key, a tick, close), a name in `enum { APP_... }`, its icon and word in
`list_item()` of `main.c`, its place in `os/link.ld`, and its name in `os/Makefile`, `sim/Makefile`, `tools/image.py` and
`tools/test_parts.py`. What it needs to go on has to be saved at once, as an alarm or an empty battery may end it at any moment.

**A new kind of song:** see [there](dev/decoders.md#a-new-kind-of-file).

## Where the rest is

| | |
|---|---|
| [Songs](dev/decoders.md) | the way of a song, all decoders, titles, speed. Also [Ogg Vorbis](dev/ogg.md), [Windows Media Audio](dev/wma.md), [Monkey's Audio](dev/ape.md) |
| [Playlists, favorites, lyrics](dev/lists.md) | lists of any length without memory for them; playing songs from anywhere one after another |
| [Library](dev/library.md) | Find music: all songs by their names, in 14 KB of memory; tags; the search |
| [Ways through Music and values](dev/ways.md) | the bar below the folders, tiles or a list, from letter to letter, what the names of songs have in common, up and down in a row with a value |
| [Covers](dev/covers.md) | pictures for folders and songs, from files and from inside songs, in memory that others leave free for a moment |
| [Sound](dev/sound.md) | the queue, volume and its limit, headphones or speaker, equalizer, the player's own sounds |
| [Bluetooth](dev/bluetooth.md) | the module, its messages, connections |
| [FM radio](dev/radio.md) | search, names and texts, the list of stations, recording |
| [Recorder](dev/recorder.md) | the list and the wave; from the microphone to the card |
| [Clock](dev/clock.md) | the clock's registers, ringing, drawing |
| [Steps](dev/steps.md) | the motion sensor, what is a step and what is not, how far off it is, the file |
| [Books](dev/books.md) | pages, chapters, what is remembered, the converter |
| [Photos](dev/photos.md) | JPEG, BMP and GIF, the picture in 9.6 KB, a program in parts |
| [Videos](dev/videos.md) | AVI and AMV, pictures that keep up with the sound, the converter |
| [Files](dev/files.md) | copying that survives a cut, formatting a card, four programs in a row |
| [Menus](dev/design.md) | measures, tiles, light and movement, the question before anything is lost, icons, a new setting; the pictures of this documentation |
| [Themes](dev/themes.md) | nine colors by one rule, the wallpaper and the startup picture in them, a new theme |
| [Names in every script](dev/text.md) | where letters come from, how a text is drawn |
| [Storage and settings](dev/storage.md) | the card, writing the flash safely, what the player remembers |
| [Starting](dev/start.md) | boot loader, firmware image, switching off, USB recovery, the startup picture |
| [Safety net](dev/net.md) | a way to USB recovery that no damage in the storage can take away |
| [Damaged tables](dev/mend.md) | what the storage's tables are like when nothing starts any more, read without the maker's drivers |
| [Installing](dev/installer.md) | which players, the order of work, what is kept on the computer, players that are not finished |
| [USB](dev/usb.md) | what a computer sees of the running player; what the controller does |
| [The player as a drive](dev/drives.md) | songs from a computer: the storages over the cable, also for programs |
| [Automatic tests](dev/ci.md) | what GitHub tests with every push, tools that are the same for everybody, builds that anybody can repeat, releases |
| [Onto the player](dev/send.md) | `nocturne add`: films, songs, photos, books and playlists of every kind, made ready and copied whole or not at all, to whatever drive there is |

## Tests

```sh
tools/test.sh              # everything, side by side; says what a test needs that is missing
tools/test.sh menu gap     # some of it
tools/test.sh @sound       # one of the groups that stand at its top
```

| Test | |
|---|---|
| `menu`, `design` | opens every screen and chooses every entry, with and without music; both storages, cards put in and pulled out; movement; every screen in every theme |
| `themes` | the startup picture in every theme, compared with the one for the boot area; the page Style with whatever may come in between, while songs play; own colors, with their card and without it |
| `redraw`, `screen` | a partly redrawn picture equals a new one; what is shown in rare moments |
| `space` | more than 220 screens [leave no room unused](dev/design.md#tests), and show buttons by their signs |
| `looks` | [the question](dev/design.md#the-question) before anything is lost, from everywhere, with whatever may come in between; the sentences below short lists |
| `text` | names in every script, compared with Unicode's rules |
| `gap` | the sound never runs out: slow cards, slow drawing, large folders, every kind of song |
| `monkey`, `fuzz` | random buttons while anything happens; thousands of damaged songs |
| `codec`, `wma`, `ogg` | every kind of song compared with ffmpeg, going to a time, damage |
| `ways` | [Play held](dev/design.md#play-held), headphones after switching on, and what counts as music |
| `tone` | the equalizer and the volume limit |
| `order` | which song follows which, with every shuffle and repeat |
| `bt`, `radio`, `stations`, `tape` | every way a connection or a station can come and go; the radio's list and recordings |
| `clock`, `clockown` | the clock and its alarm, with a card and without one |
| `steps` | how well made-up walks are counted, and that nothing is where nobody walks; days, midnight, a clock that is set, damaged files |
| `lists`, `lyrics` | playlists, favorites and lyrics against a second reader; damaged ones; the power lost after every sector of a change |
| `library`, `names` | what the Library finds in collections of 0 to 8,000 songs; tags as programs write them, whole and damaged |
| `photos` | every kind of picture against the exact mean of its pixels; the program with damaged files and storages; how long a photo takes |
| `books`, `convert` | pages compared with a second program; the converter |
| `videos` | every picture and sample against ffmpeg, both at the same time; the converter |
| `files` | copying, moving and deleting, cut off after any write; formatting |
| `memo` | a recording has every sample, also with a card that needs half a second for a write |
| `memos` | the Recorder's list: order, playing, marks; deleting, with the power lost at every single write; damaged folders |
| `aside` | Now playing and the menu of its song, to the pixel the same from Music, the Library, Files and the Recorder; and back to the same row, whatever has happened meanwhile |
| `art` | [covers](dev/covers.md#tests): pictures and songs of all kinds, whole and damaged; whose memory they are made in; the power lost at every write |
| `folders` | the next folder after the last song of one, in random trees on both storages |
| `card`, `size` | cards that fail now and then, are full or read only; every size and format from 1 GB to 2 TB |
| `kept`, `record`, `cut` | settings; the health record; power lost after every single sector written |
| `host` | parts with a model of their hardware: jack and buttons with bouncing contacts, sound queue, radio, Bluetooth module, disk layer, card, display, drawing, USB and the drives |
| `parts` | nothing calls what may not be in memory |
| `motion` | the step counter on a model of the sensor's wires, in an emulator (needs `unicorn`): what it costs, and what `tools/player.py motion` fetches |
| `flash` | an installation on a made-up player, interrupted at every step |
| `kinds` | made-up players of every kind end up with exactly the same system, and can go back to what they came with; what `nocturne check` says |
| `startup` | [the boot area](dev/installer.md#the-boot-area) of a made-up player: one copy that can start it is always whole |
| `arm` | USB recovery, the installer's time limit and the safety net on an emulated Cortex-M4 (needs `qemu-system-arm`) |
| `net` | the [safety net](dev/net.md#tests): its first instructions, and what a start is for (needs `unicorn`). With the player's own firmware, `ORIGINAL=` and `RECORD=`, also whole starts on a model of the player, with every fault of the storage that is known |
| `mend` | [the tables of the storage](dev/mend.md#tests), read from outside: pages of every kind (needs `unicorn`). With `BOOTRECORD=` and the maker's parts, also whole runs on damaged storages |
| `power`, `start`, `panel`, `page`, `shot` | switching off, the first lines of the system, the installer's programs, the picture of a real screen, in an emulator (needs `unicorn`) |
| `usb` | [a computer at the cable](dev/usb.md#tests), in the simulator: it looks into the player, presses buttons, wants it in USB recovery |
| `drive` | [songs copied over the cable](dev/drives.md#tests), in the simulator: cable pulled out, asleep, ejected, with an alarm |
| `send` | [`nocturne add`](dev/send.md#tests): twenty kinds of videos made, added, and played by the simulator; ended at any moment; drives that are full, gone, locked or worn out |
| `live`, `drives`, `usbtest` | the finished system at a model of the controller, in an emulator (needs `unicorn`): what a computer sees while it runs, its drives, and the program that tries the controller |
| `memotest` | the same with a microphone and [`tools/memotest.py`](dev/recorder.md#a-memo-of-two-minutes): a memo is recorded, played, copied, compared and deleted again (needs `numpy`, too) |
| `boot`, `nand`, `fast`, `store` | the boot loader and the storage code in the same emulator. They also need the player's own firmware: `ORIGINAL=` the image, `BOOTRECORD=` the unpacked boot program |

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
  itself; `ladder:N` holds a button or plugs headphones in, as the hardware reports them.
- **Time and pictures:** `wait:MS`, `shot:FILE.ppm`, `film:NAME:MS:N`, `state`.
- **Checks:** `expect:WHAT` and `gaps:N` stop with an error unless it is so; after `gaps:new` gaps are counted anew. `away:N` stops if the
  player was kept from its own work for more than N ms. Music from the speaker that nobody asked for always does.
- **Trouble:** `cardout`, `cardin`, `cardstuck` (it answers but never gets ready), `card:IMAGE`, `readonly:1`, `err:N`; `btdrop`
  (connection lost), `btaway:1` (out of reach until `btaway:0`), `btcall` (headphones connect by themselves), `btblank` (the module has
  forgotten everybody), `btreset`, `btmute:1`, `btloss:PERCENT`, `btnoise:PERCENT`; `fm:gone`, `fm:back`; `usb:1` (the cable);
  `stress:SECONDS:SEED`, `rand:N`.
- **A computer at the cable:** `pc:in`. `pc:next` and so on: it presses that button; `pc:go`: it wants the player in USB recovery;
  `pc:show`: its drives, `pc:done`: they may go. `pc:card=IMAGE`, `pc:own=IMAGE`: it makes that drive equal to the image. The rest is in
  `sim/pcdisk.c`.
- **Steps:** with `WALK=1` there is a motion sensor. `walk:112`: somebody makes 112 steps a minute with it, `walk:0`: stands still
  ([more](dev/steps.md#tests)).

`BUILTIN=` is the image of the player's own storage, `CLOCK=` what time it is, `SYSTEM=` the firmware image for letters of other scripts.
The head of `sim/sim.c` lists the rest, and the variables that make the pretend player slower or odd. `GAPLOG=1` tells what the
time before each gap in the sound went to, and where the program was. Use `none` instead of an image for "no card".

## On a real player

`tools/player.py` works over USB. While Nocturne runs, with the cable in, whatever it is doing:

- `state` shows where it is, and `report` how it has been.
- `key KEY...` presses its buttons.
- `peek ADDR [N]` reads its memory.
- `load [SECONDS]` measures how much its processor has to do.
- `recover` sends it to USB recovery. Somebody at the player can say no to that, but not to `recover --now`.
- `drives` lets it [show its storages to the computer](dev/drives.md#for-programs-on-the-computer), and `drives off` ends that.

The others need USB recovery, and lead there by themselves:

- `report` there shows how the last run ended, and where it was if it crashed or hung.
- `try STEP...` starts the installed system, presses the buttons given, returns to USB recovery and reports; nobody has to touch the
  player. `run STEP...` does the same with the build in `os/`, without installing it: then there are
  [no programs, and no song plays](#parts-read-when-needed).
- `poke ADDR VALUE` changes memory.
- `motion` fetches [two minutes of what the motion sensor felt](dev/steps.md#recording-a-real-walk) while somebody walked with the player.
- `tools/shot.py -s 4 OUT.png` is a picture of what is on its screen, read out of the display itself: after `try` the last screen of that
  run.

A run that goes wrong comes back to USB recovery by itself. Five more tools test one thing each:

| | |
|---|---|
| `tools/livetest.py` | [the running system](dev/usb.md#tests): everything a computer may do with it |
| `tools/drivetest.py` | [the drives](dev/drives.md#on-a-real-player) of an installed Nocturne |
| `tools/memotest.py` | [the microphone](dev/recorder.md#a-memo-of-two-minutes), and what becomes of a recording |
| `tools/usbtest.py` | [the USB controller](dev/usb.md#the-controller) itself, and how fast it is |
| `tools/try_net.py` | [the safety net](dev/net.md#on-a-real-player), from memory before it is written to a player, and from the storage after that |

## Releasing

Set the version in `VERSION`, name the top section of `CHANGELOG.md` after it (`## X.Y.Z`), and commit. `tools/release.sh --dry-run` packs
that commit and tests the package; try it on a real player. `tools/release.sh` pushes it with a tag, GitHub builds it once more, and
`tools/release.sh --publish` makes it public: from then on everybody gets it with the next `nocturne install`.
[All steps](dev/ci.md#a-release)
