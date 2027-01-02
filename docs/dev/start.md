# Starting and switching off

- [From the button to the system](#from-the-button-to-the-system) · [Boot loader](#boot-loader) · [Updates](#updates) ·
  [The firmware image](#the-firmware-image) · [Switching off](#switching-off) · [USB recovery](#usb-recovery)
- [The startup picture](#the-startup-picture) · [Light at the start](#light-at-the-start) · [Tests](#tests)
- How all this gets onto the player: [the installer](installer.md). What helps if even the player's boot program does not come to its end:
  [the safety net](net.md), which is still being tried

## From the button to the system

| | | |
|---|---|---|
| 1 | The chip's own program (ROM) | looks for a boot program in the flash. Without a good one it waits for a computer: USB recovery |
| 2 | The player's boot program | switches the display on with the startup picture, starts the storage, loads the first files of the firmware image. The installer never writes it, but for the picture |
| 3 | `os/boot/stub.c`, in the place of the original `KER_INIT.BIN` | decides what is started |
| 4 | `start.s`, then `start()` in `shell/startup.c` | Nocturne: stack, parts of the system, variables; then sound output, storages, settings, and [the light](#light-at-the-start) that leads to Home |

## Boot loader

`stub.c` looks at the buttons before anything else, so the way out never depends on Nocturne:

| | |
|---|---|
| M held | the original system, as if this loader had never run |
| VOL, Next, Previous or Back held | the installed version, whatever [updates](#updates) there are |
| Play held for 6 seconds more | USB recovery |
| "Original system" was chosen | the original system, once |
| three starts in a row that did not last a minute | the next older version, after the installed one the original system |
| a wrong checksum, a read that fails three times | the same |
| another boot program | the original system |
| else | loads the three parts of the newest version and the startup picture, checks their sums, and starts it |

The sums of the boot loader are additions, which do not show everything: not two sectors that have changed places, for one. So Nocturne's
first lines look once more at [what is packed](../DEVELOPING.md#memory) and at the first part of the system in front of it, before anything
else runs. If that sum is wrong the player restarts. That is one of the three starts. An update has another sum over all of it, which shows
that, too, but [not every start](#updates) reads that much.

Two notes at the end of the memory survive a restart: `0x137ff8` asks for the original system or the installed version once, `0x137ff0`
counts the starts and remembers which version was given up (`os/src/update.h`). The counts go back to 0 after a minute, and when somebody
switches the player off or chooses another system. **A restart for the sake of the storage takes back its own start and no other**: there
would be no end to a version that leaves a table unfinished whenever it fails.

From the first look at the storage on the watchdog runs, so a start that hangs is counted as well. So is one that crashes: while updates are
concerned the loader has an interrupt table of its own, which restarts the player at once. The installed version starts with the table that
was there before, so that the [safety net](net.md) can count its crashes: nobody else stands in for that version.

**One more part the system reads itself**, before it loads anything else: [the fifth](../DEVELOPING.md#memory), 1.5 KB with functions that all other files
in `NOCTURNE.BIN` need (`load_begins()` in `os/src/load.c`). If that cannot be read at the third try, or its sum is wrong, none of them could run: no
decoder, no program. So this start has failed as well. The system notes `START_WHOLE` and restarts. Then the loader reads all of an update, finds what is
damaged, and the version before starts. If it is the installed one that this happens to, the original system comes after the third time. A system that a
computer has sent (`nocturne.py start`, `player.py run`) has none of these files and does without.

The firmware image is in the storage twice. The boot program checks the first copy in every start and makes it anew if a sum is wrong. A page
that can no longer be read after that comes from the second copy, with one trap: the first time, the boot program's function tells the
original system about it, through a pointer that only that system sets. So the loader says that this has been done (`LAST_BLOCK`), and
`nand_system()` does the same later.

The storage controller does not reach the memory of all parts, and the boot program still runs where others belong. So each part waits
elsewhere until its place is free. `tools/test_boot.py` watches that nothing is overwritten too early. The loader reads whole sectors, and
what survives a restart begins at `0x137da0`: so the first part of the system ends at `0x137c00` (`os/link.ld`).

## Updates

The *installed version* lies in the firmware image. An *update* lies beside it and never changes it, so there is always a version to go
back to. It is built like the image: a head, a list of files, the files (`os/src/update.h`). `tools/mkupdate.py` makes one of the build,
with the three lines of `os/news.txt`, and `tools/pack.sh` lays it beside the package of every release.
The player [takes it over from a file](#how-one-gets-onto-the-player), but only where it may write to its own storage.

- **Which one starts:** the highest number that is higher than the installed version's. One that is damaged or was given up is passed over.
- **What is checked:** on most starts the head and the list of files, each by a CRC-32, and then the sums of the parts that are loaded. That takes
  26 ms, however large the update is. If anything stands in the notes on the starts before, every byte is read first: after a start that did not
  last a minute, when a part has turned out to be damaged, and when somebody has just written an update and left `START_WHOLE` there. For 1 MB
  that takes 0.6 s and for 3 MB 1.9 s, too long for every day, as [the storage is slow](storage.md) before the system runs. (All of this is
  calculated, from the measured time of a page and the instructions that run.) So a file that the start does not need may go bad later
  without being noticed, until somebody wants it: then `load()` finds that its sum is wrong, as it does in the installed version. Only
  [the one that all others need](#boot-loader) is read in every start.
- **It belongs to one installation.** Its head names the sum of that image's list of files, so installing another version over USB makes it void.
- **Its place** is between the image and the disk, where formatting does not reach: 16 MB, of which the original system may use the first
  12. The loader looks at every 2 MB from the end of the image on.
- **It is read** through the map of the storage's driver, as the disk is. A page that cannot be read arrives as rubbish without a word, so
  only the sums count. While a table of the driver still waits to be written, as after an installation, nobody looks: the installed
  version starts, and the next start finds everything in order. After three looks that hang or crash there is none.

The loader tells the system what it has started (`struct booted` in `update.h`), and `load()` reads from there, as `image_file()` does for the
texts of the languages and our own letters. Only the letters of the original system always come from the image. If the storage's driver refuses at the start of an update, that has nothing to read its programs from, and starts the
installed version instead. `tools/player.py state` says it in words, and `nocturne status` names both versions.

### How one gets onto the player

`os/src/updateapp.c` does that, a program that is only in memory while it is needed. A file `Nocturne-1.1.0.nocturne`, or any other name
with that ending, lies in the main folder of the card or of the built-in storage. The player looks for one when it starts, when a card has
come, and when a computer has let go of the storages. At the start that takes less than 10 ms, for the main folders alone; but after
that, there is another look once Home can be seen. No look takes longer than 300 ms, which is enough for thousands of files. If a program
is open when a card comes, the look waits for its end (`card_news`). The page that is there [while the player charges](liquid.md), perhaps for
hours, ends by itself when a card comes.

Whoever has only ever copied songs copies this into `Music`, too. So the folders in a main folder count, except hidden ones, where computers
keep what was deleted. The main folders come first. In 300 ms the file is found beside a thousand songs in the same folder. After a computer
had the storages the look may take a second, which is enough beside five thousand. Settings has no such limit: the page is there and looks on
(`search()`). Mail programs and phones may give the file another name. So every file that is as long as one can be, a multiple of 512
bytes, is known by its first eight bytes (`newfile.h`).

A button that is pressed during a look is not lost (`glance.h`). But a page that comes by itself takes no answer in its first 0.7 s: nobody
can have read it yet, so the button was meant for what was there before.

It asks about each file once: every computer sets the archive bit in a file that it writes, and the player takes it away (`f_seen()`).
Whoever does not want a version is not asked about an older one either. Later the file can be had in Settings > System > This player with Play,
which also has the way back to the installed version, and in Files, wherever it lies. As long as it is there,
[a point of light](system.md#a-new-version-waits) shows the way to it. Once the new version has run for a minute, its file is deleted at the
next look, but only from a main folder.

The last two of the eight places are ours (`UPDATE_OURS`), as the original system may have files in front of them. They take turns, so the
version that runs is never touched: `room_for()` goes by the head of that one, and if it cannot be read there is no place for another one.
Only `nand_place()` writes there, by the same way and with the same rules as `nand_write()` to the disk (`nandplace.h`), and it is linked
with this program alone. The order makes it safe:

1. All of the file is read, and its sums compared. If anything is wrong, nothing has changed.
2. Its first page is written with a head of zeros, and then the rest. From the first page on there is nothing that could start.
3. It is settled (`stays()`): `nand_flush()` makes sure that it is there to stay, whatever is written next, and `nand_leave()` that the boot
   program finds all of it, too. Then it is read back from the flash, and the sum compared.
4. The real head is written, with the sum of this installation, between four pages before it and four behind it that nobody needs, and
   settled as well. Then everything is read and compared once more.
5. `START_WHOLE` is left for the boot loader, which reads every byte itself, and the player restarts.

The pages around the head are there because the chip keeps two bits in a cell: if the power goes away while a page is written, one that was
written [shortly before](store.md#what-can-still-go-wrong) may be lost, too. As it is, that is never what was compared already, nor the
version that runs when the next update begins. They all go to the page right behind the update. So one may have 4,064 sectors, or 8,160 if
it takes both places.

So without power at any moment before step 4 the player starts with what it had, and after it with the new version. In between lie four
pages, 4 ms of the 930 that an update writes for. This is what comes of a cut there, tried 16 times in each page, at any microsecond of it, in
a model that does what [the real chips](store.md#pages-that-share-their-cells) do:

| The power goes away while it writes | The next start | The one after that |
|---|---|---|
| one of the two pages before the head | the version from before | the same |
| the head | the new one (7), or the one from before (9) | the same |
| its table, or the list that leads to that | the new one (15), the one from before (16), or the installed one (1) | the new one |
| behind them, the page that shares its cells with the head | the new one (6), or the one from before (10) | the same |
| behind them, one of five tables | the new one (74), or the installed one (6) | the new one |
| behind them, one of 27 other pages | the new one (432) | the same |

Another version than the new one asks about the file again; only one of them, in the fourth line, said "It went back" instead. Where the new one
starts only the time after that, its head is in the flash already, but the boot program does not find it. The driver of the version that starts
puts that in order, and the new one comes when the player is switched on the next time, whatever the answer was. The player does not restart by
itself for it. Only where the head is gone the file is needed once more, and it is still there.

The way back makes the heads of both places invalid, the one of the version that runs last. A version that the loader has given up loses its
head, too, when the player tells about it. If it has the number of the version that runs, it is a damaged copy of that in the other place: that
one loses its head without a word, and the version that runs keeps its own.

The loader can also give up a version that is whole. If the power goes away while an update is being written, it may meet wrong pages at the
next start, as it reads through tables that the system puts in order only after that: two of a hundred cuts do that. So the system that starts
instead reads all of that version by itself, before there is anything to be seen or heard (`misread()` in `updateapp.c`). If nothing is wrong
with it the player restarts, and the right version starts. That happens once, until the loader has looked and given nothing up. The sign for it
lies in the memory, at the place of the note at `0x137ff8`, so it hangs neither on the clock nor on the storage. What is damaged goes as
before, without another start. So does what the loader gives up in spite of that, or after three starts that did not last a minute.

If the chip refuses a page the storage closes, as it always does then. Up to the head the player says so, and restarts for the storage's sake.
Nobody has answered for the file yet in the player's eyes, so it asks again, and the update goes to other blocks. From the head on the new
version may be complete all the same: the boot loader finds it without the lists that were not finished, but a storage that has closed can't
tell. So the player restarts without a word, and the loader, which reads every byte, decides. The new version starts, unless the page with
the head itself is missing: then the one from before starts, and asks once more.

Both places share a block of 8 MB. So if the power goes away in the few seconds before a block that refuses is put aside, the boot program may
not find the version that runs, either. Then the installed version starts once, and the next time the right one again.

What it says when it can't be done:

| | |
|---|---|
| Not complete | the file is too short, or a sum is wrong |
| Wrong player | the head names another model |
| Not this way | a format that this version does not know, or a file larger than both places: it needs the installer |
| No room | larger than one place while the other one is in use, or nobody can tell how much of it is: after going back to the installed version there is room |
| Nothing to do | the player has this version, or a later one; not said at a start |
| Battery low | it goes on by itself once it is charged enough or the cable is in |
| Not saved | the chip has refused a page before the head, or what was written reads differently, or the sum of the installation can't be read |

While nothing may be written to the built-in storage (`NAND_WRITES` in `nand.c`), files are not looked for, and Play on the page This player
tells to install a newer version with a computer. The program takes 10 KB of the image. Of what is always in memory it takes 130 bytes,
where the menus call it, and one byte of the variables.

`tools/test_writer.py` runs the program from the build on the model of the flash, and takes the power away at every step, also with a worn
block, with full logs, and while songs are stored beside an update that runs. The model refuses what the storage's controller is not known
to reach, such as the variables of a program: so what reads a place takes it to the stack. `sim/version_test.py` goes through everything
that can be seen, and through damaged files.

### What stays for ever

The loader has two halves (`os/boot/loader.h`). The first (`stub.c`, `newest.c`) looks at the buttons, chooses a version and checks it, and
**stays on the player for as long as the installed version does**, for years perhaps. The second (`parts.c`) knows which parts a version has
and where they belong, and every update brings its own. So a later version may be made in another way altogether, but first halves of
every age have to find it, check it and call its second half. For that these things can never change:

| | |
|---|---|
| Where an update may begin | at the end of the image, or every 2 MB behind that, up to the eighth time (`UPDATE_STEP`). A larger one takes several of these places |
| Its first sector | `struct update` in `update.h`: `NOCTURNE`, format 1, the version in three bytes, how many sectors, the CRC-32 of all behind it, the sum of the installation, the CRC-32 of the list of files, the CRC-32 of the head itself. Another format is passed over by every loader that does not know it |
| Its next 15 sectors | the list of files, as in the image: name, first sector counted from the head, bytes (whole sectors), 0, the sum of all words |
| What a right head promises | that all of the update is there as it was made. Whoever writes over any of it makes its head invalid first, and a new head is written last, once everything else has been read back |
| One of these files | `NOCLOAD.BIN`, the second half: at most 8 KB, goes to `0x102000` and is called at its first byte with `struct loader` |
| What that finds, and leaves as it is if it comes back | what `loader.h` says about the memory. The watchdog runs, and wants to be fed within 5 seconds |
| The counts at `0x137ff0` and the note at `0x137ff8` | the first half counts, the system that runs sets back: after a minute, or when it is switched off (`update.h`, `power.c`). Whoever has written an update leaves `START_WHOLE` there and nothing else. What is no note, without its complement behind it, stays there as it is |
| How the storage is read | through the map as the player's own boot program finds it. So whatever driver a later version has, what it leaves in the flash has to be right for that one |

**And what lies on the disk has to suit older versions, too**, as the installed one may run again at any time. An older version takes settings in
a form that it does not know for none at all, and begins anew. So whoever changes `CFG_VER` in `keep.c`, `KEPT_VER` in `kept.h` or the
form of another file gives the new one another name and leaves the old one where it is.

What is new in a head or in `struct loader` goes into the free bytes or behind the end, and an older loader knows nothing of it. Everything
else is up to the version: how many parts, packed or not, where they go and how large they are, and what reads the storage once it runs. If
8 KB are not enough the second half reads the rest itself: it may even be a whole loader with other rules, which then looks for a version
somewhere else. `os/boot/later.c` is a second half in which nothing is as it is now, and the test starts it with today's first half.

And as the installed version may run again at any time, because a button was held or the update given up, it has to get along with what a
newer one has left behind: settings, the counts of the steps, the tables of the storage, memory that survives a restart.

## The firmware image

`tools/image.py` makes it from the original system in the maker's update, whatever system is on the player. The original system stays inside
and goes on working. Added are:

| | |
|---|---|
| `KER_INIT.BIN` | the boot loader, with the original file inside it |
| `A02OS.BIN`, `NOCMORE.BIN`, `NOCSIDE.BIN` | the system in three parts |
| `NOCBOOT.ART` | the startup picture |
| `NOCTURNE.BIN` | all that the running system reads |

`NOCTURNE.BIN` is made like an update: one free sector, 15 with a list of files, and the files, their places counted from its own beginning. They
are the built-in pictures, the texts and letters of all languages, and the decoders and programs that are
[read when they are needed](../DEVELOPING.md#parts-read-when-needed). Up to 0.9 each of them was a file of the image. But the image's own list
has room for 239, and the original system has 139. `load_begins()` looks for `NOCTURNE.BIN` once at every start. From then on a part is found in
it as in an update, only that the sectors are counted from another place.

The player refuses an image of another size than it was given at the factory. So the room, 6 MB, is taken from the pictures and the voice of
a dictionary that no menu of the original system offers. For players that expect [another size](installer.md#the-size-of-the-system) it is made
in that one. Anything unexpected in the original stops the build.

## Switching off

**The light** goes first, in 0.54 s: a word, and then the whole picture draws together to the line that lies across it, and that to a point, as on
an old television (`light_out()` in `powermenu.c`). What is saved before it, what is switched off after it, and what is saved when nobody looks any
more has the same order as without it (`power_sleep()`). With the point the light behind the display is off, too, before Bluetooth, which
may take a moment. The code is in one part with that of [the start](#light-at-the-start) and is read while the word is there. Where it cannot be
read, the light behind the display goes down in steps. A dark player goes off without all that.

`power_off()` follows the original system step by step. Bluetooth goes off first: its module would feed the player through the data pins.
With the cable in, the hardware cannot go off. Then the player stays dark and charges until Play is pressed or the cable is pulled out. If it
is still on after the last step, as the cable has gone in meanwhile, all begins anew: half a second after the cable is out, and every ten
seconds without one.

The registers that stay powered while the player is off (the power unit from `0xc0010020` on, the wake-up pin `0xc01c0304`, the clock from
`0xc0030000` on) lose a write that comes within two processor steps after another one. Measured: with none or one step in between it is lost
every time, with two never. Always use `lasting()`, which waits a millisecond, and `rtc_keep()` after the clock's. Otherwise the player goes
off without knowing what may wake it. Then only the chip's own reset starts it again: Play held for more than 8 seconds.

**When nothing works any more:** `wdt_poll()` runs in every wait and restarts the player when Back is held for 8 seconds. If even that does
not run, the watchdog does it. `crash.c` keeps a health record of this run and the one before in memory that survives a restart, and in the
settings file.

## USB recovery

It is a routine in the chip's ROM, and waits forever. `recovery.c` calls it directly, so the picture stays on the screen, with a timer
beside it: if no computer answers, or the cable is pulled out, the player restarts. A computer can also
[send the running player there](usb.md#while-nocturne-runs).

The ROM carries out commands inside its USB interrupt. A program sent by the computer starts right after the command that asks for it, with
an interrupt table of its own, and would hang at the first tick. So `recovery.c` stops the timer in that same interrupt. Until then the timer
runs, while `nocturne start` sends the new system to where this one is: what it calls lies in the second part (`os/link.ld`), which nothing
sent over USB reaches.

## The startup picture

The very first picture lies in the boot area, behind the player's own boot program, in two copies. `tools/bootlogo.py` changes it last: only if the
boot program is exactly the known one, and one copy at a time, while the other has just been read back as good. If the picture is all that
is missing, the system is complete, and running the command again finishes it.

As soon as the system runs, it shows the same picture again, in the theme that is chosen: before its first picture it reads the theme from
the clock's registers (`kept_theme()`). A player without a choice, or with colors of its listener, begins in teal. The maker's program can
show only one picture: that is in the theme that was chosen at the last installation (`kept.chosen()`). `nocturne install` writes it anew
if another one is chosen now, also when the version is the same.

| | |
|---|---|
| `assets/boot.png` | the picture that is painted |
| `os/art/startup.pic` | what `tools/mkart.py` makes of it for the boot area: 128 × 160 numbers of a byte, and what they mean in each theme (`struct startup` in `startup.h`) |
| `os/art/boot.art`, `boot.pal` | the same for the system: only the colors that the picture has, those of three themes in the first file, of six in the second. Both are only in memory while it starts |
| `bootlogo.picture(theme)` | the plain picture out of that file, in one theme |
| `os/art/install.art` | the words and numbers of the installation, without colors (`tools/mkinstall.py`). `tools/screen.py` puts them under the startup picture, both in the player's theme |

If the power has gone away in the middle of copying, the storage has much to put in order before anything else can begin, and the picture would stand
there for seconds. From the second one on a line of light grows in it until all is done, in the theme that is chosen (`storage_works()` in
`shell/startup.c`). How far that is says the driver (`nand_progress`). Where an alarm has switched the player on, all stays dark.

## Light at the start

The maker's program has switched the display on and put the light on, and its picture stays there while Nocturne gets ready. `lcd_lit()` sees
that, and `lcd_take()` takes the panel over as it is: no reset, no moment in the dark. Only if nobody has put it on, as with `nocturne start`,
does `lcd_init()` do that, and the picture fades in. The light goes from the maker's level to the listener's in single steps meanwhile.

Then `light_score()` in `shell/startlight.c` plays a short score of light to the startup sound, 1.15 s, in pieces of that sound (48 ms):

| Piece | Sound | Light |
|---|---|---|
| 0 to 7 | a tone slides up | a ring runs outward from the heart of the wave and leaves the picture calm behind it, and there the line of the wave ignites, from the middle to both edges |
| 3 to 16 | | the two triangles of the picture turn in from the depth |
| 8, 12, 16 | every fourth note of an arpeggio | another ring; with the third one the triangles lock into their places |
| 20 | and one more | the last ring, a faster one: Home is behind it |

- The pixels of the picture get brighter, bright ones more than dark ones, and black stays black. So it is the same for all themes, for the mark that is
  there when the picture is damaged, a ring with the wave through it, and for the listener's own `boot.bmp`.
- One thing is drawn over the picture, if it is ours: its triangles (`light_turn()`), lines of light like those of the [solids](design.md#solids). They turn
  about the upright axis, each its own way, ever slower, with a trail of three pictures, and flash up where they belong. The large one stays above the
  small one: they are never seen in each other. They are nowhere behind the name, and the last ring takes them away. The corners are measured in
  `assets/boot.png`: whoever changes that picture changes them, too.
- Between two rings the picture keeps two thirds of its brightness: it wakes up, it does not flicker.
- What the first ring has not reached is not drawn at all. So the maker's picture may be in another theme: the colors come with the ring.
- The sound is made where the picture lies in memory. So that is moved to the place of the decoders before it begins; no song plays yet.
- The clock leads, not the sound: with the startup sound switched off it is the same. After an installation, which has a sound of its own, it takes 0.9 s.
- Nobody waits for it. A button ends it, and does at Home what it does. If the storages have taken long, the light goes faster, or there is none, so that
  Home comes no later than it did without it. A picture that takes long makes the light rest for a moment; it never jumps.
- Where an alarm has switched the player on, there is neither light nor sound before it rings.

A picture costs about as much as one of Home, and those of the last ring up to twice that. So the processor runs at 144 MHz meanwhile (`speed_hurry()`),
unless it has stopped working at a high speed before.

The code for all that is a part of its own, `parts/light.bin` (`AT_LIGHT` in `hw.h`), 5.6 KB together with that for [switching off](#switching-off) and with the colors of the startup picture for six themes: the three others have theirs in the picture itself. Without this part the picture has the colors of the first theme.
It comes to the place of the decoders, over what the start has done with by then: the setup of the built-in storage, which `link.ld` puts there
first for that reason. So this is the order at the end of `start()`:

1. What Home shows is read, such as the wallpaper.
2. The part is read while the maker's picture stands (`player_light()`), and the picture is moved.
3. From now on nobody needs the place of the startup picture. What Home needs there has to be read here, as the last ring uncovers it.
4. Sound and light.

If the part cannot be read, or the system was started over USB, the picture stands still, with its sound, until it is time for Home.

## Tests

| | |
|---|---|
| `boot` | the boot loader, with the player's own firmware and boot program, in an emulator |
| `update` | the same with updates, on a model of the flash: which version starts, whatever lies there, cannot be read or fails to run |
| `writer` | an update is written by the system from the build, on the same model: the power goes away at any step, a block is worn, the logs are full, songs are stored meanwhile. `--all` takes every step, `--cuts N` so many of each case |
| `version` | everything that the player says about updates, in the simulator: when it asks and when not, the file in a folder, twice or under another name, wrong and damaged files, the card pulled out, a weak battery, the way back |
| `start` | the first lines of the system, and USB recovery while the system is replaced |
| `light` | [the light](#light-at-the-start), picture by picture, from the maker's to Home: in every theme, with a picture of the listener's, without a sound, with slow storages, with a button in the middle of it, and with an alarm |
| `power` | switching off, with a model of the power unit: nothing may wake the player again or leave it half on |
| `arm` | USB recovery on an emulated Cortex-M4 |

The installer has [tests of its own](installer.md#tests).
