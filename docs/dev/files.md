# Files

- [Four programs in a row](#four-programs-in-a-row) · [What is not shown](#what-is-not-shown) · [Never half a file](#never-half-a-file) ·
  [What FatFs lacks](#what-fatfs-lacks) · [Checking and formatting](#checking-and-formatting) · [Beside the music](#beside-the-music)
- [Limits](#limits) · [Memory](#memory) · [Tests](#tests) · [On a real player](#on-a-real-player)
- What it does: [the manual](../MANUAL.md#files-on-the-player)

| File | |
|---|---|
| `os/src/files.c` | the storages, folders, the menu, where to: in two parts that take turns |
| `os/src/fileask.c` | counts what was chosen, and asks; the details |
| `os/src/filejob.c` | copies, moves, deletes; undoes what was cut short |
| `os/src/card.c` | checks and formats a card |
| `os/src/files.h` | what they tell each other |
| `os/src/filewalk.h` | the way through all folders, for the second and the third |
| `os/src/filecount.h` | counts how much of a storage is in use, for the first two and the Recorder |
| `os/src/fileui.h` | ring, lines, answers, signs; each program is linked with what it uses of it |
| `os/src/fs.c`, `fs.h` | the last part: changes that FatFs has no functions for |
| `sim/files_test.py`, `sim/fat.py` | tests; a reader, filler and strict checker for FAT12, FAT16, FAT32 and exFAT, independent of the code it checks |

**Off for now:** as long as nothing is [written](storage.md#writing-it-safely) to the player's own storage (`nand_writes`), **Copy to...**
and the menu of what is in it say that only a computer can change it. There are **Open**, **Copy to** a card and **Details** then. What is
said here about writing there works without another change from the day that is turned on.

## Four programs in a row

One has no room for all of it. So each is a program of its own (`app.h`), of which only `files.c` has a tile. What is to come next is said
by `app_next`, two programs at most, and `app_page`, which the next one begins with; `main.c` opens it when the one before ends. The job
itself lies in `scratch`. A program ends as its `key()` returns 0, or by itself with `app_busy = APP_OVER`, also in the dark.

The first of them is larger than its place all the same. What the pages of the storages need (`PART(DISKS)`) and what those of folders and
their menu need (`PART(FOLDER)`) lie one over the other behind the rest, as
[the parts of Photos](photos.md#files-and-parts-that-take-turns) do. `need()` reads the one that is not there, which only functions of the
common part may call, or they would come back to something else. So nothing is drawn at once when the page changes: `redraw()` only notes
it, and `draw_fresh()`, the last thing in `key()` and `tick()`, gets the part and draws. The linker sees to it that neither part uses the
other, and the simulator (`HERE()`) that nobody calls one that is not there. If one cannot be read, that is said, and Files ends.

While `app_busy` is set, `tick()` is also called with a dark screen or behind Now playing, the player does not switch itself off, and
`card_tick()` leaves the card alone. With 2, for a card that is half formatted, an alarm and the sleep timer wait as well.

`look_again()` is there for all that changes from outside. If a song has been deleted that was opened here, the same folder is read again,
and the next file takes its place in the list. With another card its page comes, or its topmost folder.

An alarm takes the place of any other program, and afterwards `main.c` opens that one again. `make_way()` in `close()` sees to it that
this is Files at the same place; only if work was cut short it is the program that did it, which then finds `PAGE_OVER` and says so.

Settings, Storage opens the page of a storage directly (`PAGE_OWN`, `PAGE_CARD`).

## What is not shown

`is_own()` in `library.c` tells the files that the system keeps for itself, by the beginning of their names: `A02OS.`, `A02BOOKS.`,
`LIBRARY.IDX` and `.queue.m3u8`. Whoever deletes one loses something without knowing what. Files leaves them out of its lists and does not
count them; only **Details** does. Whatever shows files should ask it, and a new file of that kind belongs into it. `Radio.txt` and the
folder `Style` are not among them, because people write those themselves.

`shown()` in `files.c` also leaves out what computers keep for themselves (`System Volume Information`, `$RECYCLE.BIN`, `FOUND.000`,
`.Trashes`, `.Trash-1000`, `.Spotlight-V100`, `.fseventsd`, and `._` with the name of another file), and at the top of the player's own
storage what the maker's system has made for itself there: `*.LIB`, and the folder `Customize Playlist` as long as nothing is in it.
Elsewhere files with such names are somebody's, and shown.

The two storages are always called **Built-in** and **SD card**. The name of a card is an entry in its root folder; `read_name()` looks
for it in the first four sectors of that. The player's own storage has a name from the factory, which nobody knows, so it is not
mentioned.

## Never half a file

At any write the card may be gone or the battery empty. Between two moments at which the file system is in order, `filejob.c` keeps what
the changed sectors of tables and folders held before: a *note*, like the journal of other file systems.

- It lies on the storage itself, in sectors that nobody uses: in front of the first table on FAT32 and exFAT, in front of the partition
  with FAT12 and FAT16. `note_at()` (`fs.h`) is its head; the old sectors lie before that, up to 43, and in front of them the path of the
  folder in which a file is only half there. Nothing is noted where something else lies. A file (`own_file()`) would have to be written
  with the same tables that it protects, or, for a card, into the player at every change; and it would not go with the card into another
  player.
- `disk_watch` in `diskio.c` asks before each write. If it comes from FatFs' window, `keep()` first writes the old sector, then the head
  with sums of what is there before and after. Data of files goes by unseen: free clusters may hold anything.
- It is also asked before a single sector is read, and then lets the song read on. What `keep()` itself reads goes past it: at that moment
  the window waits to be written, and a song on the same storage would put something else there.
- Settings, favorites and steps wait until the work is done (`save_later()` and `battery_tick()` in `main.c`): new files among them could
  fill the note, and then no more changes are allowed.
- `commit()` begins a new note when half of the room is used, or after 1.5 seconds. If a file is not finished by then, the note says where
  its entry is, and it is deleted when the rest is undone. That stays so until the next `commit()`, also when the file is finished before.
  Large files get all their clusters first, then the data.
- `mend()` puts back the old sectors, if all of them hold what the head says. If one does not, a computer has worked with the card in
  between, and only the second copy of the table is made equal to the first.
- The file that is only half there goes in both cases, if its folder is still found by its path, and in it, at the same place, a file that
  begins and ends where the note says. After a quick format all of that may still be readable, but no path leads there any more.

It runs when a storage is started (`card_start()` in `main.c`) while no other program is open, when that program is left, and when Files is
opened. [Until then nobody writes there](storage.md#two-storages). At the start of the player it takes 2 seconds at most: the rest of a
very large file goes when Files is opened, and is in nobody's way until then.

If something cannot be read or written, the job ends, and all is put in order at once (`fail()`). After a bad contact of a moment that
works, so the page only says *It was interrupted*. *The storage can't be written. Copy your files elsewhere* comes when the next job there
fails, too, when nothing could be put in order, or when something else is read back than was written. `file_failed` remembers the last
failure until the player is switched off. It is not written down: a storage that has just failed gets nothing but what puts it in order,
and there may be no note yet. What lies in its place then is not one, nor is the number in it that of a sector to write to.

**The marks of a recording** (`MEMO0001.MRK`) go with it if it was chosen by itself. `find_marks()` in `fileask.c` looks where their entry is
(`job.place`), and `walk()` returns them after the recording, once more with `A_FILE`. They get the name that the recording has got at the
other end, stay if it could not be read, and are not counted as a file of their own. Marks without a recording that lie there already belong
to nothing, and give way. In a folder that is chosen as a whole every file goes by itself.

**A job is about one card.** Cards that were formatted in the player have the same folders at the same places, so a job remembers which
card it began with (`job.card`). It stops when another one is in, or when the file system had to be read anew. A question closes when a
card goes in or out.

Something is moved to the other storage by copying all of it first; only then the old one is deleted. Deleting a file of some GB changes
thousands of sectors of the table. `f_remove()` does that in pieces from its beginning, each with a note; the entry begins with what is
left.

What it cannot do: without at least 17 such sectors, or 44 with exFAT (a card without partitions and with FAT12 or FAT16, an unusual
formatter) nothing is noted, and a cut may leave a half file and lost clusters, as with any other device. If a computer has written on the
card before it was put in order, there may be lost clusters.

**How much is free** a FAT32 card says itself. But other devices delete songs and do not always write that down, so a card that was full
may say so for ever. FatFs here does not believe a number below 32 MB (`mount_volume()`), and Files none below what it needs: then it is
counted, 4 KB of the table at a time (`count_on()`), and with the next change the card has the right number, too.

## What FatFs lacks

`fs.c` has it, so that `ff.c` stays nearly as published; the linker puts it into `filejob.c`'s place (`link.ld`). The changes in `ff.c`
itself are marked *Nocturne*. They are about a loss of power, about the free space above, about a damaged size of the table, and about a
new folder on exFAT for which there is no room: it gives back what it took.

| | |
|---|---|
| `f_place()`, `f_openat()` | an entry by its place in the folder. Two names may differ in nothing but their case, and asking for one gives the first |
| `f_where()` | the place of a file that was just made |
| `f_name()` | the whole name in UTF-8: up to 765 bytes, where `FILINFO` has room for 255 |
| `f_remove()` | takes an entry away and frees its clusters, a piece at a time |
| `f_moveat()` | moves an entry, with its dates and attributes, on the same storage |
| `f_settle()` | writes what is still to be written |

In `ffconf.h` are `FF_USE_CHMOD` for hidden and read-only copies, and dates: `get_fattime()` in `alarm.c` gives the clock's, or
`disk_date`, that of the file which is copied. Without a clock it is the first day of 2025.

## Checking and formatting

**Check card** reads all over the card, writes into free places and reads that again. So it finds cards that are slow, worn out, or
smaller than they say. No file is touched.

**Format card** does not use `f_mkfs()`: that places the parts elsewhere than the SD Association's program, and there is no room for it
beside the rest. `layout()` makes a list of up to 12 regions, each empty but for its first 16 KB, which `build()` makes. All sizes in
sectors:

| Card | System | Partition begins | Tables at | Files begin | Cluster |
|---|---|---|---|---|---|
| up to 32 GB | FAT32 | 8192 | just before the files | a multiple of 8192 | 64; less below 2 GB |
| to 128 GB | exFAT | 32768 | +16384 | +32768 | 256 |
| to 512 GB | exFAT | 65536 | +32768 | +65536 | 512 |
| above | exFAT | 131072 | +65536 | +131072 | 1024 |

It is written in three steps, and read again after each: first the old list of partitions goes, then come all regions, then the new list.
In between the card is one without any file system, never one that looks finished. The table of small and capital letters of exFAT is made
from `ff_wtoupper()`.

The SD Association's program gives cards up to 2 GB FAT16. Here they get FAT32, which every computer reads as well; that way there is one
path less to test.

## Beside the music

Copying works for 12 ms at a time, in pieces of 4 KB out of `strip` while a song is open, and 16 KB out of `codec_mem` otherwise. The song
reads on before each piece. What is read ahead covers 150 ms (WAV) to 300 ms (MP3) for a write; a card that needs longer for one makes a
gap, whoever writes to it. The player's own storage may need two seconds, so there the music stops first (`stops()`).

A song on the card that is being changed needs the same tables, and FatFs has one place for a sector of them or of a folder (`win`). So
the song may only read on where FatFs has nothing in there that it still needs: `watch()` allows it at single reads (`calm`), but `get()`
and `put()`, which `keep()` uses in the middle of a write, switch the watch off.

FatFs wipes a folder's new cluster in a row, up to 512 KB, which would be longer than the song can wait. So `watch()` writes only its
beginning at that moment, enough for the first entries. `wipe()` does the rest piece by piece between FatFs' calls, before anything else
is done and before `commit()`: a cut in between undoes the folder. Where nothing can be noted, all of it is wiped at once.

FatFs as published links such a cluster to the folder first and wipes it then. `dir_next()` in `ff.c` turns that round, for everybody who
writes: marked as used, wiped, linked, and then the first entry. So a cut leaves at most a cluster that belongs to nothing, never the
entries of an old folder.

In such a write the button would not be seen; `wdt_feed()` asks `glance()` meanwhile.

## Limits

- FAT32 has no files over 4 GB. They are left out, after it has asked, and so are files with names that cannot be written.
- A dot or space at the end of a name is left out in a copy, as Windows does.
- What lies more than 31 folders deep, or in folders whose names together have more than 255 letters, cannot be copied.
- The player's own storage cannot be formatted.

## Memory

| | Code and constants | Variables |
|---|---|---|
| `files.c`, what is always there | 5,984 bytes of 6,144 | 13,612 |
| .. the part for storages, or that for folders | 3,272 or 3,912, of 4,608 | |
| `fileask.c` | 6,804 of 10,752 | 5,100 |
| `filejob.c`, with its part of `fs.c` | 10,688 | 8,164 |
| `card.c` | 8,880 | 680 |

Stack: at most 1.7 KB from any of the four down to `player_fill()`, 1.6 KB to the drivers of the storages.

A folder of any size opens: about 370 entries with names of 20 letters fit into memory, those around the highlight, and beyond them it is
read again. With 3,000 songs that takes about half a second in the simulator, and formatting a card of 32 GB 17 seconds. Both are to be
measured on a real player.

## Tests

`python3 sim/files_test.py [part of a name]...` goes through the real screens. After each step both storages have to be in order for
`fat.py`, and everything that was not meant untouched, byte by byte.

- **Cuts:** it takes down all writes, puts both storages together as they were after each of them, lets the player start on that, and
  wants every file whole: as it was or as it should become. That includes cuts while the start itself puts things in order.
- **Awkward:** scattered files, long and short ones in turn, folders that grow, hardly any free place, storages with other sizes of
  sectors.
- **Beside the music:** a song from the same card as the files, on every file system, with small and with large clusters: no gap in it,
  and the card is right for `fsck.fat` and `fsck.exfat`, not only for the player's own message. What is free on these cards holds remains
  of old folders, and nothing of them may be left behind the end of a new one.
- **Everything else:** cards pulled out, exchanged, full, locked, worn out, with a false size; writes of two seconds; names in all
  scripts; 3,000 files; files over 4 GB; the alarm, the radio and its recordings, the power menu, the dark; every page in every style;
  random buttons.
- **Formatting** from 64 MB to 2.2 TB: the layout is worked out a second time in Python, and `fsck.fat` and `fsck.exfat` look at the
  result.

`FULL=1` cuts after every write instead of some, and copies a file of 4.6 GB for real. `PICTURES=folder` keeps a picture of every page.

Steps of the simulator for this: `pull:N` pulls the card out at the Nth write, `until:text=...` waits for something, `tap:MS` presses Back
for a moment while the player is busy, `fake:N` and `lost:N` are cards that lie, `readonly:2` is a locked one; `sim IMAGE mend` does only
what a start would; `BOTHLOG=file` takes down the writes to both storages, `NOPROGRAM=10+n` makes program n unreadable, and `NOPART=n` the
part of `files.c` that is read as the nth.

## On a real player

None of this has been tried there yet. Take a card without anything of value.

1. **Check card**, and look whether the two speeds are plausible. Does a folder open without a pause after the first screen? 4 KB of the
   program are read then.
2. **Format card**; then see whether a computer, a camera and the player's original system take it, and what they say its size is.
3. Copy a folder of 100 MB to the card while a song plays from it: no gap? Stop another copy with Back.
4. Pull the card out in the middle of a copy, put it in again, and let a computer check it (`fsck.fat -n`, `fsck.exfat -n`).
5. Hold Play for 8 seconds in the middle of a copy, which cuts the power; the next start should leave no half file.
6. As soon as the player's own storage is written to: copy a song there and back, compare the two on a computer, and try Back while it
   writes.
