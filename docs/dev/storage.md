# Storage and settings

- [Two storages](#two-storages) · [The card](#the-card) · [The player's own storage](#the-players-own-storage) ·
  [Writing it safely](#writing-it-safely) · [What the player remembers](#what-the-player-remembers) · [Settings](#settings) · [Tests](#tests)

## Two storages

| | |
|---|---|
| `library.c` | shows the folders of both as one library, and knows which song follows which |
| FatFs (`os/lib/fatfs`) | FAT and exFAT |
| `diskio.c` | drive 0 is the card, drive 1 the player's own storage. Finds the file system, reads ahead, notices another card |
| `sd.c`, `nand.c` | the hardware |

Rules for whoever reads or writes a file:

- Call `player_fill()` between two file operations, or music stops. It does nothing if it is called from within its own reading. Never
  read from `wdt_feed()`, nor while a picture is being sent.
- For a write some cards need a fifth of a second, which a song has in memory only when it has just read on. `feed_well()` (`fed.h`) waits
  for that. A file that is only written over ends with `f_done()` (`fs.h`): its folder is not written again.
- FatFs keeps one sector of each file system in memory, its window, and must not be entered again while it is at work: what it writes next
  would be in the wrong place. The exception is the moment before a single sector is read. There FatFs itself lets a song read on when it goes
  through a folder or looks for room ([`turn()`](large.md#the-song-goes-on)), and `disk_watch` does so before every single sector:
  during [long work in Files](files.md#never-half-a-file) and [in the Recorder](recorder.md#beside-a-song), and while
  [covers](covers.md#beside-the-music) are looked for. The way to a place far behind in a large file leads through hundreds of sectors of
  the card's table, all in one call. At anything else the simulator stops (`sim/window.c`).
- Files may have been [cut short](files.md#never-half-a-file) on a storage. Nobody else writes there until `filejob.c` has undone that, or it
  would take along what is new. `store_look()` finds its note as soon as anything is read, and FatFs then calls the drive write protected.
  So ask `can_write()`, which knows the locked card, too, and say `no_place()` if there is none. A text of your own about a
  missing card goes through `or_closed()`: [why](store.md#what-the-listener-reads).
- The controllers are given addresses in the main memory only (`0x100000` to `0x137fff`). For any other place, and for odd addresses,
  `diskio.c` copies, which costs time.
- `diskio.c` reads 8 sectors ahead for small reads, as a card needs milliseconds to find each place. This lasts 200 ms at most, less than
  it takes to change a card.

**What is there twice.** Without its tables of files and its first sectors nothing in the player's own storage can be found. So nobody gives up
at a page there that cannot be read: `disk_twin()` in `diskio.c` tells which sector has the same contents, and `nand_read()` takes that one.

| | its twin |
|---|---|
| a sector of a table of files | the same one in the other table. FatFs writes both, and so do computers and the maker's system |
| the first page: the boot sector, and how many clusters are free | the page behind it, where `own_storage()` keeps a copy. It makes that at a start, and again if a computer has changed the layout, but only if the page is not used |
| what else is in front of the tables | the page before, which is as empty |
| folders, and songs | none |

The flash takes a page of 16 KB at a time. When less is saved in such a page, `nand.c` makes up the rest of it from the twins, and it is in order
again. Otherwise nothing could be saved there ever again. A computer that has the player as a drive gets the twins, too, until it gives the
disk another layout (`laid_out()` in `usbdisk.c`). A card has no twins: some devices keep only the first of its two tables, and after one bad
contact FatFs would go on with an old one.

FatFs does not know the newer kind of partition table (GPT). `partition()` finds the first partition with a FAT in it and lets FatFs see
that as the whole card.

## The card

`sd.c` starts cards of every size, with the steps and the timing of the original system: four data lines at 24 MHz, the clock of the
crystal. Then it asks the card whether it takes up to 50 MHz, which nearly all do, and tells it to. From then on data go at 48 MHz, twice
as fast as in the original system. That clock comes from the PLL of the processor, divided by 2, 3 or 4, so the processor's speed cannot
change during a transfer (`go()` in `speed.c`). Commands stay with the crystal.

A failed transfer is tried again: if it went at 48 MHz, with the crystal's clock, which then stays until the card is started anew; from the
second time on with a slower one (6, then 1.5 MHz). Before that the controller is reset (`afresh()`): what has stayed in its FIFO would go out in
front of the next transfer, and one that waits for the clock's contact would never end. A card is known by its serial number (`sd_id`). It is
noticed within two seconds when it is put in, pulled out or exchanged; the same card goes on where it was after a bad contact (`disk_card()`).
What a worn-out card took but could not keep, it says in its next answer and in no other. `wait_ready()` looks for that, and it counts as a
failed transfer. The same goes for an answer that nobody has heard.

**Knocks.** When the player falls, the card's contacts are away for some thousandths of a second. A card that does not answer is asked again for
up to 150 ms, counted from when its silence began (`KNOCK_MS`). Then the transfer is ended, in which it has stayed all the time, and comes once
more. If the supply was away as well, the card has forgotten everything, even its address. It is started anew in the middle of the transfer
(`again()`), and nobody else has to know: a song plays on, a file is copied to its end. This only happens if all was well less than two seconds
before, and with the same card. If it is another one, nothing that was meant for the last one gets into it, or comes from it, until
`disk_card()` has seen to that. What was written in an open transfer before may be lost with the supply, and `sd_end()` says so.

Still open: while a card is asked for these 150 ms, a song in the player's own storage is not read on either, and what waits of an uncompressed one
lasts for 96 ms. So it can stop for up to a tenth of a second when a card is pulled out while a list is on show. `wait_ready()` could call
`player_fill()` in between, as `wake()` does, where only `sd_here()` asks: then nobody waits for a sector.

**Refused.** A worn card may take nothing any more, and can still be read. But FatFs keeps a sector that it could not write, and tries that once
more before it reads any other one. So whoever reads next would fail as well: Files would say that the card can't be read, Pulse would have none of
the listener's patterns, the stopwatch would forget its laps, and of all alarms only the next one would be known. `disk_card()` has the file
system read anew then, once after each refusal, and what was refused is given up. While something is recorded, from the microphone or the radio,
`disk_again()` asks instead: that file has to stay open, and `recorder.c` tries the same once more. A song that plays from such a card meets the
refusal as well, in the middle of all this, and opens its file again. Nobody is told that the card was out because of that.

**Counting.** The blocks of a transfer have no numbers. If only a contact for data is away, for some millionths of a second, and exactly while
whole blocks go by, all checksums are right, but every sector after that is in the wrong place. A card that is told before how many are wanted
(command 23, all newer ones know it) stops by itself after them. Then one is missing at the end, and the transfer comes once more. So
`sd_read()` tells it, for more than one sector. When a card is started it has to show once that it can do that. Where a contact breaks once it soon
does so again, so what is read once more is counted, too; only the last of four tries goes without, for a card that has forgotten how. If it does
not work five times in a row, it is given up. Two makers are left out, as in Linux: some of their cards hang then. When something is written the
card answers to each block. The open transfers of `sd_flow()` cannot be counted, as nobody knows how much a computer still wants. So after the
first error it reads piece by piece, each one counted, until the card is started anew.

Tried on a real player with a card of 512 GB, its lines switched off by the program: with the clock away for 3 to 250 ms while it was read, or
the data for 3 to 700 ms while it was read or written, no transfer failed for good, and no sector was wrong. A card that was told to forget
everything in the middle of reading or writing went on after 0.26 seconds, twelve times out of twelve.

This is what a card of 512 GB gave in a real player, in MB a second, piece after piece:

| Pieces of | Reading, 24 MHz | 48 MHz | Writing, 24 MHz | 48 MHz |
|---|---|---|---|---|
| 4 KB | 6.9 | 9.8 | 4.4 | 5.2 |
| 8 KB | 8.6 | 13.7 | 5.4 | 7.1 |
| 16 KB | 9.9 | 17.1 | 7.0 | 10.1 |
| 32 KB | 10.6 | 19.5 | 8.6 | 13.9 |
| all in one transfer | 11.6 | 23.0 | 11.4 | 22.5 |

The last line is what copying over the cable uses. A computer sends or asks for one piece right behind the other. `sd_flow()` leaves the
transfer open after each, so the next one goes on without a command, for which a card needs about a millisecond every time. `sd_end()` ends it
and says whether the card has kept all since then. Whoever wants something else from the card ends it first, without having to think of it,
and an error that shows only then is not lost: it waits for the next `sd_end()`. A card can be left waiting in an open transfer for a second at
least.

419 MB from all over it were read at 48 MHz with the processor at 96, 144 and 192 MHz, and not one transfer failed. The controller can take
the data over at sixteen moments after the clock. At every clock and speed only one of the last three was wrong; `sd.c` uses the sixth. For
giving data out only the third was wrong; it uses the ninth.

## The player's own storage

`nand.c` uses the driver inside the player's own boot program, which has just used it to load the system, and leaves its tables in memory.
The first lines of the system (`start.s`) copy the driver out of the way of the stack. Then `nand_init()` checks it word for word,
corrects it, and calls it. Nothing of it is part of this project. Started over USB, or with another version of the boot program, there is no
such storage. After an installation the tables may be unfinished: then the player restarts once by itself.

`nand_system()` reads the firmware image beside it, and `nand_mapped()` the [update](start.md#updates) that runs. The
[parts read when needed](../DEVELOPING.md#parts-read-when-needed) come from the one that was started: `load()` and `load_sectors()` see to
that. The [letters of the original system](text.md#where-the-letters-come-from) always come from the image.

**The clock.** The boot program leaves the controller of the storage with the 24 MHz of the crystal. The PLL of the processor gives it more,
and the driver knows how much its chip can take: `read_page()` lets it choose. Measured on a player, the same pages each time and always with
the same contents:

| Processor | Clock of the controller | A page | A page of the file table |
|---|---|---|---|
| any | 24 MHz | 5.0 ms | 6.6 ms |
| 96 MHz | 96 MHz | 1.4 ms | 1.9 ms |
| 144 MHz | 72 MHz | 1.8 ms | 2.4 ms |
| 192 MHz | 96 MHz | 1.3 ms | 1.8 ms |

What changes often, as the file table and the folders, lies in a *log* ([below](#writing-it-safely)), and the driver reads the table of that
log first, each time.

A chip that is old, cold or hot might take less than that. So a page gets one try with the higher clock, which only counts if it comes back
right, with fewer than 24 wrong bits in each KB (40 can be corrected). Any other is read again from the beginning by the crystal's clock. If
that does better in more than one page of 17, or in eight in a row, the player goes on without the higher clock until its next start.
`tools/player.py report` tells how many pages it was. A page that is as weak by the crystal's clock, or needs a second try there, is not
among them: that is not the fault of the clock. So whoever judges a page by the bits that were corrected (`corrected()`) can trust any
number from 24 on, and `read_slowly()` gives the smaller ones by the crystal's clock, too.

Everything else goes by the crystal's clock: writing, emptying, what the chip says of that, and the looks at what a page says of itself, as
most of the pages that a start looks at are empty. Between two pages it is the clock, too, as the speed of the processor may change there,
and with it that of the PLL.

**Second tries.** If too many bits of a page are wrong, the driver reads it again with other levels, up to seven times with the chips of
Intel, which can take a tenth of a second. The sound cannot wait that long. So it gets its turn before each of these tries (`next_try()`),
and both let the song read on before each page. The maker's driver asks for each KB of such a page by itself, which takes 6.5 ms. With the
quick try before the first of them the sound waits 6.8 ms at most (`tools/test_nand.py`). In the simulator, `SYSREAD=150000` makes every
page of the system that slow.

## Writing it safely

**Off for now:** `nand_writes` in `nand.c` is 0. A real player refused the first write: the boot program puts its lists right behind itself,
before the blocks of the firmware image, and an earlier version never wrote to the first eleven blocks. Nothing was damaged. A player has
since shown all its tables, and what a start and a save would write; rebuilt in the model, that takes the same steps one by one.
Until a player has also written them, nothing is written there, neither at the start nor later. This chapter says how it works when it is on.
And on a player without the safety net in its boot program, it stays off: see [Writing the built-in storage](store.md#only-with-the-safety-net).

A real player is tried with `tools/player.py try WORD 3`, and it goes back to USB recovery by itself:

| Word | |
|---|---|
| `look` | copies all tables of the storage, and says what does not fit the rules below |
| `dry` | also goes through the start and a save, and lists every page and block that would have been written or emptied |
| `sums` | reads every file, and compares it with the last time and, with `--with FOLDER`, with this computer. Then it asks each page in use which one it is, and says [how many are read as another one](store.md#is-it-the-page-that-was-asked-for) |
| `start` | what the start has to put right is really written, and nothing else: of a storage that this system has never written, some 30 steps: pages of its tables, and empty blocks that are emptied once more. No page of the disk. The first thing to try |
| `write` | what the start has to put right, a small file and the settings are really written, and every step is listed. Each is read back before the next one; the first that is not in the flash as it should be is the last one |
| `files` | after a good run with `write`: a hundred files and one of 100 MB are written as in everyday use, and read back. When called again, after another start, they are read once more, half of the hundred are written anew, all are read, and then deleted. It says how many were not as they should be, and how long the longest wait was. Each time takes about ten minutes |
| `far files` | the same, but in its first run the one file goes to the second chip, the hundred to the third, and the large one to the fourth. Without that word all of them lie behind the songs, which may be in the first chip alone |

`card`, the last word, has nothing to do with this storage: see [A real card](large.md#a-real-card).

The cable is off meanwhile. So each of them ends by itself if it takes too long, between two blocks or two files: `look`, `dry` and `start` after three minutes, `write` after five, `sums` after eight and
`files` after twenty-five (`late()` in `trial.c`). The notes say where it was given up, and the player goes to USB recovery as after any other. On a player with 830 MB of songs `look` took 11 seconds
in all, `dry` 17 and `sums` 161.

An empty block that is in no table is told as well, but it is no fault if another system has written last. When the boot program makes its tables anew, as after each installation, it
keeps some of the first empty blocks for lists, and forgets those that it then does not need (`rules()` in `tools/storage_notes.py`). Nothing is in them, and it is only one or two, even after many
installations. The next start that may write puts them into the list again. If something is in such a block, or if this system has written last, it is a fault.

**Before anything is written on a real player**, `tools/storage_plan.py` says what will happen there. From a `look` it makes the same storage in the model, lets the system do `dry` and `start` in it, and lists each
step. Then it compares the notes of each trial with that, one step after the other, and the tables at its end as well. Which pages `write` takes depends on the files that are there, so for those there
are rules: a page goes only into the next free place of a log, an empty block or a list, a block is only emptied after another one has got all of its pages, and the tables have to follow from the steps.
Each function returns what is not as it should be. A script calls them, and goes on only if there is nothing:

| Trial, in this order | What has to be empty |
|---|---|
| `look` | `before(look)`: in order, nothing closed, and room for all trials in the lists. Then `planned = plan(look)`, with the system that runs on the player, and `planned["wrong"]` |
| `sums` | `sums(first, first, FILES, BYTES)`: nothing unreadable. These are the ones that all others are compared with |
| `dry` | `dry(planned, notes)` |
| `start` | `start(planned, notes)`; then another `look`: `same(notes, look)`; and `sums(first, sums)` |
| `write` | `write(look, notes)` with the look right before it; then `same()` and `sums()` as above. Only the file of the settings may be new |
| the original system, once | `sums()`, and `before()` of another `look` |
| `files`, twice | `files(notes, 0)` and `files(notes, 1)`, each with `sums()` after it, and `before()` of a last `look` |

At the first line that comes back: stop, write nothing more, keep the notes. All songs can be read as before then.
The plan can also be made after this system has written, and after an installation: which lists have moved to other blocks, and where the firmware image is, it takes from the `look`.

A flash chip is written in pages of 16 KB and emptied in blocks of 8 MB. A changed page goes to the next free one of a *log*, a second
block for the same place. Tables say where the newest copy of each page is. When the 14 logs of a zone are used up, or one is full, it is
copied together with its old block (*merged*).

The driver does that, but it neither asks the chip whether it took a page, nor survives every loss of power. In the model of
`tools/storage_sim.py` it loses saved data without a word. So `nand.c` adds what is missing, in short (all of it, with the reasons, is in
[store.md](store.md)):

- **A loss of power.** The boot program then rebuilds the tables from what each block says of itself. That is unambiguous only if the
  tables are marked as being changed first, if a copy in progress never looks newer than its log, and if replaced blocks are emptied after
  the new tables are written. So that is the order here. Every page is complete before the next begins.
- **A full log.** If its pages are all in order, it becomes the block itself, without a copy. If the power goes away when one page or none
  is missing, the boot program does the same but does not note it down, and 8 MB are lost. So a log takes the old block's place eight pages
  before its end, and what follows is written into the block.
- **Worn blocks.** Every page is read back at once. If one is not as it should be, the save is refused and nothing more is written, until the
  block is put aside and everything in order: before the player restarts for that, or goes off. It is not marked as bad, as the boot program would then make the
  storage smaller, with all that lies behind. With too many of them the storage is only read.
- **Mistakes.** Three of the driver are corrected: with a full directory it emptied the wrong block; it could wait forever; and a page of which one KB cannot
  be read passed as a good one if another KB of it could be read at last with other levels. Two of the boot program are made good at the start: a table
  written into a log that needs none, and one that never arrived.
- **What another system has left.** The original system and its boot program can lose 8 MB, and go on with wrong tables after that. The start looks at all chips first. If something is not in order, nothing is
  written or emptied anywhere, all can be read as before, and `nand_closed()` is below 0 and [says why](store.md#only-what-is-in-order-is-written-to). `look` says it, too. Only a computer can put that in order.
- **Out of reach** are the boot program and the firmware image: `forbidden()` stands before everything that writes or empties. Between the
  image and the disk only `nand_place()` writes, with [a new version](start.md#how-one-gets-onto-the-player), by the same way as to the disk.

Merging takes up to ten seconds. So `nand_tidy()` does it in advance: in the dark while nothing plays, and, when `nand_due()` says that it
cannot wait, when the player is switched off; a button ends it (`nand_hurry`). `settings_save()` asks `save_later()` first, and leaves the
file until then, or to the end of the song if writing it would be heard: when `nand_due()` says so, and with songs of more than 100 KB a second.
At another speed they count two or three times ([more](tempo.md#when-something-is-saved)).

If saving fails all the same, the storage is closed until the next start, which the player then makes by itself when nothing is to be heard and the
battery is good enough (`store_tick()`).

For long recordings `nand_lend()` collects pieces until a page is complete, so that they cost one page for every 16 KB.
[Recorder](recorder.md#into-the-players-own-storage) and radio use it.

## What the player remembers

It belongs into the player and not onto a card. `own_file("/NAME")` gives the path; 0 = there is no place, so each program has to work without
its file. Reading and writing are two questions. What lies on a storage that takes nothing, or on a locked card, is known all the same: only
opening it to write fails, and `no_save()` has the words for that.

| The player's own storage | `own_file()` | |
|---|---|---|
| takes what is saved | in the player | |
| has closed for now (`nand_closed()` above 0): the battery was weak at the start, or a save went wrong | in the player | It is read. Until the next good start nothing is saved, not on a card either: nobody would look for it there then |
| has closed for good (below 0), or a copy that was cut short there could not be put in order | on the card, or in the player if none is in | `own_open()` reads the player's as long as the card has none |
| is only read by this version (`nand_writes` 0) | on the card, or 0 | |

`other_file()` is the same name in the other storage. Programs that remember one thing for each book, film or song look there, too, but what is
in `own_file()` counts more: a card may have a file from an earlier version, or from the time when it took the player's place.
`sim/weak_test.py` goes through all of these files, with an empty battery, a closed storage, and cards that come and go.

| File | What it holds | Without it |
|---|---|---|
| `A02OS.CFG` | the settings, below | the registers have them |
| `A02OS.ALM` | the alarms, and their songs ([alarms](clock.md#the-files)) | the clock's registers have the next one |
| `A02OS.CLK` | laps, timer ([clock](clock.md#the-files)) | the laps are gone when the program closes, the rest when the player goes off |
| `A02OS.STP` | the steps of a year, twice ([steps](steps.md#the-file)) | today's are known until the player goes off |
| `A02OS.PUL` | ten patterns of Pulse, twice ([Pulse](pulse.md#the-file)) | they are gone when it closes |
| `A02BOOKS.CFG` | places and marks in books ([books](books.md#what-is-remembered)) | the last four books, until the player goes off |
| `Radio.txt` | the stations, as a text that people can change ([radio](radio.md#the-list)) | they are known until the player goes off |
| `A02OS.VID` | where the last 15 films were left ([videos](videos.md#places)) | they are known until the player goes off |
| `A02OS.PLC` | where the last 63 long recordings were left, twice ([places](tempo.md#the-places)) | they are known until the player goes off; the registers have the last one |
| `LIBRARY.IDX` | the names of all songs, for the [Library](library.md#the-file) | they are read anew each time it is opened |
| `A02OS.SNG`, `A02OS.WK1` and `WK2`, `A02OS.LS1` to `LS3` | the same for more songs than fit into memory, [always on the card](library.md#its-files) | the Library has room for some thousands |
| `Music/Favorites.m3u8` | [favorites](lists.md#favorites), a playlist | there are none |
| `.queue.m3u8` | what the Library [lets play](lists.md#songs-from-anywhere-one-after-another) | the songs of the same folder follow |

Each but the last has a way to survive a loss of power at any sector: two copies written in turn, less than one sector, or changes in
place. Files says what they are before it deletes one (`own[]` in `fileask.c`).

What is made of an EPUB lies beside the book instead, and is made anew if it is not there ([EPUB](epub.md#the-text-and-where-it-lies)).

## Settings

A setting has a name in `enum { SET_... }` of `shell/shell.h`, a tile in `group_of[]`, its icon and words in `choice()`, and what Play does
with it in `change()` or `leads_on()` (all in `shell/choices.c`). The lists show them in the order of the enum. The simulator stops at one without a tile, and at a list longer than the
screen.

What they are set to is kept twice:

- in the file `A02OS.CFG`, in two copies written in turn. Only there is the playlist that plays. `CFG_VER` changes when the file does;
  `understood()` reads those of earlier versions, too.
- in four spare registers of the clock (128 bits, `kept_fields()`), at once after each change. These bits are all in use. The first word
  has a check sum, and next to it the theme and the brightness in one number (`kept.h`): these two places never change, so that also a
  program that starts before the system can read the theme. Of the last Bluetooth device the bits hold 12, enough to find it among those
  that are paired, and of a song in the player's own storage a sum of its name with its place, to about 4 seconds. One bit says that they are
  newer than the file (`alone`), as it could not be written. But what began with the defaults, since no file could be read, has another check
  sum (`KEPT_NEW`), and gives way to any file that is found later.
  How [a recording is made](recorder.md#how-it-is-recorded) is not among them: that is in the file alone.

A setting that is a number from 0 on has one line in `fields[]` (`keep.c`): its place in the file, how many bits it gets in the
registers, its place in `set` and how large it may be. Saving and loading go through that list, in the order of the registers.

When the bits move, change `KEPT_VER`, by two because of `KEPT_NEW`, and add their new order to `tools/kept.py`. With it the [installer](installer.md#order-of-work) brings the
settings of an older version into the new order, so that an update forgets nothing. `settings_reset()` sets all of them back, and the test
for it compares every bit with those of a new player.

## Tests

| | |
|---|---|
| `store` | the real `nand.c` in an emulator writes at random to chips of many shapes, loses the power at any moment, wears blocks out, and compares every sector. `fsck.fat` looks at the files the system has written |
| `nand` | the parts read when needed, with a model of the storage |
| `card`, `size` | cards that fail now and then, are full or read only; every size and format from 1 GB to 2 TB |
| `twins` | pages of the tables in the player, and its first one, that cannot be read: every song sounds the same, and the next save puts them in order. And a folder of which a part is lost |
| `order` | which song follows which, with every shuffle and repeat, across both storages |
| `kept`, `cut`, `record` | what is remembered, also from older versions; the power lost after every sector; the health record |
| `weak` | what is remembered is there although the battery was empty and the built-in storage has closed, without a card, with one, and with one that comes and goes |
| `host` | `disk_test.c`, `sd_test.c`: the layers below FatFs with a model of the controller and of cards with a worn contact (`sdhw.h`); `usbcard_test.c`: such a card as a drive at a computer ([drives.md](drives.md#tests)) |
