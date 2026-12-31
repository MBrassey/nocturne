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
  would be in the wrong place. The one exception is the moment before a single sector is read. There `disk_watch` lets a song read on:
  during [long work in Files](files.md#never-half-a-file) and [in the Recorder](recorder.md#beside-a-song), and while
  [covers](covers.md#beside-the-music) are looked for. The way to a place far behind in a large file leads through hundreds of sectors of
  the card's table, all in one call. At anything else the simulator stops (`sim/window.c`).
- Files may have been [cut short](files.md#never-half-a-file) on a storage. Nobody else writes there until `filejob.c` has undone that, or it
  would take along what is new. `store_look()` finds its note as soon as anything is read, and FatFs then calls the drive write protected.
  So ask `can_write()`, which knows the locked card, too, and say `no_place()` if there is none.
- The controllers are given addresses in the main memory only (`0x100000` to `0x137fff`). For any other place, and for odd addresses,
  `diskio.c` copies, which costs time.
- `diskio.c` reads 8 sectors ahead for small reads, as a card needs milliseconds to find each place. This lasts 200 ms at most, less than
  it takes to change a card.

FatFs does not know the newer kind of partition table (GPT). `partition()` finds the first partition with a FAT in it and lets FatFs see
that as the whole card.

## The card

`sd.c` starts cards of every size, with the steps and the timing of the original system: four data lines at 24 MHz. A failed transfer
is tried again, from the second time on with a slower clock (6, then 1.5 MHz). A card is known by its serial number (`sd_id`). It is
noticed within two seconds when it is put in, pulled out or exchanged; the same card goes on where it was after a bad contact
(`disk_card()`). What a worn-out card took but could not keep, it says in its next answer and in no other. `wait_ready()` looks for that,
and it counts as a failed transfer.

## The player's own storage

`nand.c` uses the driver inside the player's own boot program, which has just used it to load the system, and leaves its tables in memory.
The first lines of the system (`start.s`) copy the driver out of the way of the stack. Then `nand_init()` checks it word for word,
corrects it, and calls it. Nothing of it is part of this project. Started over USB, or with another version of the boot program, there is no
such storage. After an installation the tables may be unfinished: then the player restarts once by itself.

`nand_system()` reads the firmware image beside it, for the [parts read when needed](../DEVELOPING.md#parts-read-when-needed) and the
[letters](text.md#where-the-letters-come-from).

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
`tools/player.py report` tells how many pages it was. A page that is as weak by the crystal's clock is not among them: that is not the fault
of the clock. So whoever judges a page by the bits that were corrected (`corrected()`) can trust any number from 24 on, and `read_slowly()`
gives the smaller ones by the crystal's clock, too.

Everything else goes by the crystal's clock: writing, emptying, what the chip says of that, and the looks at what a page says of itself, as
most of the pages that a start looks at are empty. Between two pages it is the clock, too, as the speed of the processor may change there,
and with it that of the PLL.

**Second tries.** If too many bits of a page are wrong, the driver reads it again with other levels, up to seven times with the chips of
Intel, which can take a tenth of a second. The sound cannot wait that long. So it gets its turn before each of these tries (`next_try()`),
and `nand_system()` lets the song read on before each page. In the simulator, `SYSREAD=150000` makes every page of the system that slow.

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
| `sums` | reads every file, and compares it with the last time and, with `--with FOLDER`, with this computer |
| `write` | what the start has to put right, a small file and the settings are really written, and every step is listed. Each is read back before the next one; the first that is not in the flash as it should be is the last one |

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
  is missing, the boot program does the same but does not note it down, and 8 MB are lost. So a log takes the old block's place two pages
  before its end, and what follows is written into the block.
- **Worn blocks.** Every page is read back at once. If one is not as it should be, the save is refused and nothing more is written, until the
  block is put aside and everything in order: before the player restarts for that, or goes off. It is not marked as bad, as the boot program would then make the
  storage smaller, with all that lies behind. With too many of them the storage is only read.
- **Mistakes.** Three of the driver are corrected: with a full directory it emptied the wrong block; it could wait forever; and a page of which one KB cannot
  be read passed as a good one if another KB of it could be read at last with other levels. Two of the boot program are made good at the start: a table
  written into a log that needs none, and one that never arrived.
- **Out of reach** are the boot program and the firmware image: `forbidden()` stands before everything that writes or empties.

Merging takes up to ten seconds. So `nand_tidy()` does it in advance: in the dark while nothing plays, and, when `nand_due()` says that it
cannot wait, when the player is switched off; a button ends it (`nand_hurry`). `settings_save()` asks `save_later()` first, and leaves the
file until then, or to the end of the song if writing it would be heard: when `nand_due()` says so, and with songs of more than 100 KB a second.

If saving fails all the same, the storage is closed until the next start, which the player then makes by itself when nothing is to be heard and the
battery is good enough (`store_tick()`).

For long recordings `nand_lend()` collects pieces until a page is complete, so that they cost one page for every 16 KB.
[Recorder](recorder.md#into-the-players-own-storage) and radio use it.

## What the player remembers

It belongs into the player and not onto a card. `own_file("/NAME")` gives the path in the player's own storage, or on the card if the
player can't write there; 0 without a card. As long as `nand_writes` is 0, that means: on the card, or nowhere. So each program has to work
without its file. What lies on a locked card is known all the same: it can be read, only opening it to write fails, and `no_save()` has the
words for that.

| File | What it holds | Without it |
|---|---|---|
| `A02OS.CFG` | the settings, below | the registers have them |
| `A02OS.CLK` | laps, timer, the alarm ([clock](clock.md#the-file)) | the clock's registers have the alarm. The laps are gone when the program closes, the rest when the player goes off |
| `A02OS.STP` | the steps of a year, twice ([steps](steps.md#the-file)) | today's are known until the player goes off |
| `A02BOOKS.CFG` | places and marks in books ([books](books.md#what-is-remembered)) | the last four books, until the player goes off |
| `Radio.txt` | the stations, as a text that people can change ([radio](radio.md#the-list)) | they are known until the player goes off |
| `A02OS.VID` | where the last 15 films were left ([videos](videos.md#places)) | they are known until the player goes off |
| `LIBRARY.IDX` | the names of all songs, for the [Library](library.md#the-file) | they are read anew each time it is opened |
| `Music/Favorites.m3u8` | [favorites](lists.md#favorites), a playlist | there are none |
| `.queue.m3u8` | what the Library [lets play](lists.md#songs-from-anywhere-one-after-another) | the songs of the same folder follow |

Each but the last has a way to survive a loss of power at any sector: two copies written in turn, less than one sector, or changes in
place. Files says what they are before it deletes one (`own[]` in `fileask.c`).

## Settings

A setting has a name in `enum { SET_... }` of `main.c`, a tile in `group_of[]`, its icon and words in `list_item()`, and what Play does with
it in `activate()`. The lists show them in the order of the enum. The simulator stops at one without a tile, and at a list longer than the
screen.

What they are set to is kept twice:

- in the file `A02OS.CFG`, in two copies written in turn. Only there is the playlist that plays. `CFG_VER` changes when the file does;
  `understood()` reads those of earlier versions, too.
- in four spare registers of the clock (128 bits, `kept_fields()`), at once after each change. These bits are all in use. The first word
  has a check sum, and next to it the theme and the brightness in one number (`kept.h`): these two places never change, so that also a
  program that starts before the system can read the theme. Of the last Bluetooth device the bits hold 12, enough to find it among those
  that are paired, and of a song in the player's own storage a sum of its name with its place, to about 4 seconds.

A setting that is a number from 0 on has one line in `fields[]` (`settings.c`): its place in the file, how many bits it gets in the
registers, its place in `set` and how large it may be. Saving and loading go through that list, in the order of the registers.

When the bits move, change `KEPT_VER` and add their new order to `tools/kept.py`. With it the [installer](installer.md#order-of-work) brings the
settings of an older version into the new order, so that an update forgets nothing. `settings_reset()` sets all of them back, and the test
for it compares every bit with those of a new player.

## Tests

| | |
|---|---|
| `store` | the real `nand.c` in an emulator writes at random to chips of many shapes, loses the power at any moment, wears blocks out, and compares every sector. `fsck.fat` looks at the files the system has written |
| `nand` | the parts read when needed, with a model of the storage |
| `card`, `size` | cards that fail now and then, are full or read only; every size and format from 1 GB to 2 TB |
| `order` | which song follows which, with every shuffle and repeat, across both storages |
| `kept`, `cut`, `record` | what is remembered, also from older versions; the power lost after every sector; the health record |
| `host` | `disk_test.c`, `sd_test.c`: the layers below FatFs with a model of the controller and of cards with a worn contact |
