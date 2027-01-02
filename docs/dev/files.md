# Files

- [Programs in a row](#programs-in-a-row) · [What is not shown](#what-is-not-shown) · [Never half a file](#never-half-a-file) · [New
  names](#new-names) · [What FatFs lacks](#what-fatfs-lacks) · [Checking and formatting](#checking-and-formatting) · [Beside the
  music](#beside-the-music)
- [Limits](#limits) · [Memory](#memory) · [Tests](#tests) · [On a real player](#on-a-real-player)
- What it does: [the manual](../MANUAL.md#files-on-the-player)

| File | |
|---|---|
| `os/src/files.c` | the storages, folders, the menu, where to: in two parts that take turns |
| `os/src/filelist.h` | a part of it: what is in the folder on show, or around the highlight if that is a long one |
| `os/src/fileask.c` | counts what was chosen, and asks; the details |
| `os/src/filejob.c` | copies, moves, deletes; undoes what was cut short |
| `os/src/nameapp.c` | the page of letters for a new name or a new folder, and the rules for names |
| `os/src/name_letters.h` | a part of it: letters that change the one before them |
| `os/src/namejob.c` | gives the name, or makes the folder; lists and places follow |
| `os/src/name_lists.h`, `name_places.h` | its two large parts: the lists; where songs, films and books were left |
| `os/src/card.c` | checks a card; the pages for that and for formatting one |
| `os/src/card_size.h`, `card_format.h` | its two large parts: how much a card really holds; what is written to one that is formatted |
| `os/src/files.h` | what they tell each other |
| `os/src/filenote.h` | how a change is noted so that it can be undone, for `filejob.c` and `namejob.c` |
| `os/src/filewalk.h` | the way through all folders, for `fileask.c` and `filejob.c` |
| `os/src/filecount.h` | counts how much of a storage is in use, for `files.c`, `fileask.c` and the Recorder |
| `os/src/fileui.h` | ring, lines, answers, signs; each program is linked with what it uses of it |
| `os/src/fs.c`, `fs.h` | the last part: changes that FatFs has no functions for |
| `sim/files_test.py`, `sim/rename_test.py`, `sim/fat.py` | tests, the second for new names; a reader, filler and strict checker for FAT12, FAT16, FAT32 and exFAT, independent of the code it checks |

If the player's own storage [takes nothing more](storage.md#writing-it-safely) until the next start (`nand_writable()`), **Copy to...**
and the menu of what is in it say that it can't be changed. There are **Open**, **Copy to** a card and **Details** then.

## Programs in a row

One has no room for all of it. So each is a program of its own (`app.h`), of which only `files.c` has a tile. What is to come next is said
by `app_next`, two programs at most, and `app_page`, which the next one begins with; the shell opens it when the one before ends. The job
itself lies in `scratch`; the player uses that place, too, so `filejob.c` puts it there again when it ends. A program ends as its `key()`
returns 0, or by itself with `app_busy = APP_OVER`, also in the dark.

The first of them is larger than its place all the same. What the pages of the storages need (`PART(DISKS)`) and what those of folders and
their menu need (`PART(FOLDER)`) lie one over the other behind the rest, as [the parts of
Photos](photos.md#files-and-parts-that-take-turns) do. `need()` reads the one that is not there, which only functions of the common part
may call, or they would come back to something else. So nothing is drawn at once when the page changes: `redraw()` only notes it, and
`draw_fresh()`, the last thing in `key()` and `tick()`, gets the part and draws. The linker sees to it that neither part uses the other,
and the simulator (`HERE()`) that nobody calls one that is not there. If one cannot be read, that is said, and Files ends.

While `app_busy` is set, `tick()` is also called with a dark screen or behind Now playing, the player does not switch itself off, and
`card_tick()` leaves the card alone. With 2, for a card that is half formatted, an alarm and the sleep timer wait as well.

`look_again()` is there for all that changes from outside. If a song has been deleted that was opened here, the same folder is read again,
and the next file takes its place in the list. With another card its page comes, or its topmost folder.

An alarm takes the place of any other program, and afterwards the shell opens that one again. `make_way()` in `close()` sees to it that
this is Files at the same place; only if work was cut short it is the program that did it, which then finds `PAGE_OVER` and says so.

Settings, Storage opens the page of a storage directly (`PAGE_OWN`, `PAGE_CARD`).

## What is not shown

`OWN_FILES` in `library.h` tells the files that the system keeps for itself, by the beginning of their names: `A02OS.`, `A02BOOKS.`,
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
- Settings, favorites and steps wait until the work is done (`save_later()` and `battery_tick()` in `shell/rest.c`): new files among them could
  fill the note, and then no more changes are allowed.
- `commit()` begins a new note when half of the room is used, or after 1.5 seconds. If a file is not finished by then, the note says where
  its entry is, and it is deleted when the rest is undone. That stays so until the next `commit()`, also when the file is finished before.
  Large files get all their clusters first, then the data.
- `mend()` puts back the old sectors, if all of them hold what the head says. If one does not, a computer has worked with the card in
  between, and only the second copy of the table is made equal to the first.
- The file that is only half there goes in both cases, if its folder is still found by its path, and in it, at the same place, a file that
  begins and ends where the note says. After a quick format all of that may still be readable, but no path leads there any more.

It runs when a storage is started (`card_start()` in `shell/storages.c`) while no other program is open, when that program is left, and when Files
is opened. [Until then nobody writes there](storage.md#two-storages). At the start of the player it takes 2 seconds at most: the rest of a
very large file goes when Files is opened, and is in nobody's way until then.

If something cannot be read or written, the job ends, and all is put in order at once (`fail()`). After a bad contact of a moment that
works, so the page only says *It was interrupted*. *The storage can't be written. Copy your files elsewhere* comes when the next job there
fails, too, when nothing could be put in order, or when something else is read back than was written. `file_failed` remembers the last
failure until the player is switched off. It is not written down: a storage that has just failed gets nothing but what puts it in order,
and there may be no note yet. What lies in its place then is not one, nor is the number in it that of a sector to write to.

**The marks of a recording** (`MEMO0001.MRK`) go with it if it was chosen by itself. `find_beside()` in `fileask.c` looks where their
entry is (`job.place`), and `walk()` returns them after the recording, once more with `A_FILE`. They get the name that the recording has
got at the other end, stay if it could not be read, and are not counted as a file of their own. Marks without a recording that lie there
already belong to nothing, and give way. In a folder that is chosen as a whole every file goes by itself. The text that the player has
made of an [EPUB](epub.md) goes with that in the same way.

**The lyrics of a song** (`.lrc`) do so, too, if it is copied or moved. But somebody has put them there, and nothing of that kind may give way
or be missed by another song. So `find_beside()` leaves them where they are if a second song of that name lies beside them and the first
one moves away, if there are some of that name at the other end, or if the song gets a number there; and deleting a song leaves them, too.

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
counted, 4 KB of the table at a time (`count_on()`), and with the next change the card has the right number, too. If the table cannot be read,
nobody knows (`nobody_knows` in `files.c`): then **Parts can't be read** stands there, and no number, also where all on it is about to be deleted.

## New names

`nameapp.c` asks for the name, `namejob.c` gives it. Files opens the first with `JOB_NAME` or `JOB_FOLDER`, and the Recorder's list does
so with `JOB_NAME`. Both are opened again afterwards, with that file highlighted (`PAGE_FILE`, `file_dir`, `file_name`).

**The page of letters** has six rows of six in sight, and beside them what else is needed, so that no key is far. All buttons move the
light the way they lie. **Next** and **Previous** alone reach everything, row after row, and M and VOL go over the name from the last row
to the first. A name of eight letters takes about 30 presses.

- `cell[]` holds the letters: first the alphabet of the language in use, which is the translation of `abcdefghijklm` and `nopqrstuvwxyz`
  in `lang/`, six letters to a row. Then digits, all signs that Windows allows in a name, a to z for whoever has others, and the rest of
  Latin-1. None is there twice.
- What is no letter by itself shows what it makes of the letter before it: the tones of Vietnamese (`add_tones()`, `toned()`) and the
  small and voiced kana (`turned()`). Korean letters join to syllables as they are typed (`syllable()`). In Hebrew and Arabic the rows
  begin at the right.
- `past[]` holds every step with what it took away. **Back** undoes one, and leaves when there is none.
- The old name is chosen as a whole (`whole`): a letter takes its place, and moving the cursor keeps it.
- If an alarm comes, `close()` leaves what was typed in the job, with a sum, and the page goes on with it afterwards.

**The rules.** Dots and blanks at both ends are left out, as Windows does. An ending of up to five letters and digits is kept beside the
name. `finish()` refuses names that a device of Windows has (`device()`), that something in the folder has already, also as its short name
of eight letters (`taken()`), and those of `OWN_FILES`. Only capitals may be changed, too. A name without any change is not written.

**What stays in its place.** `fixed` in `files.c` lists what the player finds only under its name and where it is, on both storages: the
folders at the top, `Favorites.m3u8`, `Radio.txt`, and in `Style` theme, wallpaper, the one before it and the startup picture. The menu
has **Move to...** and **New name** for these, too, but pale, and they only say why: where somebody expects one of them, there must not be
**Delete**. A new file or folder of that kind belongs into that list.

**One change, then the rest.** `noted()` gives the name under a note, like any change by `filejob.c`: after a cut the start undoes it, or
it is done. Then follows whatever knows the file by its name, each for itself and whole:

| What | How |
|---|---|
| Lyrics (`.lrc`), marks (`.MRK`), and the text of an EPUB | get their new name in the same change |
| The song that is open, and the list it is played from | `follow_song()` changes the paths in memory; the sound goes on |
| Lists: favorites, playlists, what is to come next | `all_lists()` reads each on both storages. `rewrite()` writes one that is concerned anew beside the old, line by line as it was, and that takes its place |
| Where a long recording, a film or a book was left | `places_too()` changes the key in their files; after a move to the other storage `places_there()` does (see below) |
| The song of an alarm | `in_alarms()` changes its path in the file of the alarms, also after a move (see below) |
| Covers and the index of the Library | nothing: both are made anew |

`led()` decides whether a line in a list leads to that file. It goes the same way as `list_find()` in `lists.c`: both storages, folder
after folder from the end of the path, and it asks what is there. So a line that has led to another song of the same name still does.

A `%41` in the new name is no code for an A, and [the player finds it as it is](lists.md#finding-the-songs). Other programs may not. So in a
list that has such codes and no space in any path, as VLC writes them, the `%` becomes `%25`, also in a line that had no code so far
(`addresses()`).

**On a large card** the walk to all lists takes longest: 9 seconds for 16,000 songs in 4,400 folders, and a list with all of these songs 6
more. With all the rest a new name takes 18 seconds there. It is as short as that because `f_pass()` goes over the songs without a look at
their names, `led()` is only asked about lines that have the old name in them, and a list is written in pieces of 4 KB. After 0.3 s the
page says "One moment", and a light runs round in a ring as long as it lasts (`tell_so()`). What has been read of a list lies where
pictures are made, so its line is read again after each of them (`next_line()`).

**After a move** `namejob.c` comes once more behind `filejob.c`, for places, alarms and lists. It asks nobody what has been done: a path is
changed only if nothing is where it leads, and the song is where it should be now. A list gets the new path from the top of the storage if it
had the old one like that, as the player writes its favorites, or if the song is on the other storage; else seen from its own folder
(`from_list()`). Where something of that name was there already nothing is changed, as they might get the wrong song.

- A long recording is known by its name, its size and its storage ([places](tempo.md#the-places)), films and books only by the first two. So
  for what has gone to the other storage `places_there()` walks through it there. `A02OS.PLC` is in memory meanwhile and written once at the
  end, however many songs there are, and of each that has a place the old one has to be gone.
- A list that has moved itself keeps its songs. `look_through()` knows where it was (`old_list`), and `leads()` looks at each entry twice,
  seen from there and from where the list is now. Only if that makes a difference the entry is written anew, seen from the new folder, or
  in the other storage with its whole path. So if a folder takes along a list and its songs, nothing in the list changes, whatever else is
  called like them in the folders for music, and an entry that leads nowhere stays as it is. One that was found in a folder for music
  changes only if the list goes to the other storage, or if there is another song of that name beside the list now (`nearer`). A list that
  is copied stays the same, byte for byte.
- Only then "Moved" is on show, here and not in `filejob.c`, which has sent `JOB_MOVED`: whoever reads it may switch off. Until then the ring
  goes on. If the power goes away before, the alarm has the old path and rings with First light.
- If the move was stopped while the songs were deleted in their old place (`THEY_GO`), each of them that has gone is followed, also by a list
  that was left behind in the old folder, where the entry may be only the name of the song. The new place has all of them by then. Before
  that nothing has gone, and Files is there again at once.
- If the card is out by then, nothing is changed: what cannot be seen has not gone.

If a card fails while the lists follow, the file has its new name, the storage is put in order, and a list may still have the old one.

If something is written to the player's own storage, which may take two seconds, the music fades out for that moment (`hush()`).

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
| `f_newname()` | the same for a new name, which may also differ from the old one in nothing but its capital letters |
| `f_pass()` | goes over all files whose names do not end with one of some letters, five times as fast as reading them |
| `f_settle()` | writes what is still to be written |

In `ffconf.h` are `FF_USE_CHMOD` for hidden and read-only copies, and dates: `get_fattime()` in `alarm.c` gives the clock's, or
`disk_date`, that of the file which is copied. Without a clock it is the first day of 2025.

## Checking and formatting

**Check card** reads all over the card, writes into free places and reads that again. So it finds cards that are slow, worn out, or
[smaller than they say](#cards-that-hold-less-than-they-say). No file is touched.

**Format card** does not use `f_mkfs()`: that places the parts elsewhere than the SD Association's program, and there is no room for it
beside the rest. `plan()` makes a list of up to 12 regions, each empty but for its first 16 KB, and says which function makes these. All
sizes in sectors:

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

### Cards that hold less than they say

Many cheap cards say that they hold 2 TB and have 32 GB. What is written behind their real end is lost, or it lies where something else was: a
card that begins anew after 64 GB has its first file there, too. Nothing tells the listener, as the card gives back for a while what it has just
been given: that is in the memory through which everything goes. `measure()` finds out in 13 seconds, or 25 if it is such a card, and also how
much there really is. A card that is formatted is measured before anything else is written to it, one that is checked at the beginning.

1. **Is the beginning there twice?** Sector 0 is compared with those at 8 MB, 16 MB, 32 MB and so on. If one is the same, the card begins anew
   there. Nothing has been written until then.
2. **Marks**, one sector each, are written at places twice as far each time, from 8 MB on, and one near the end. The last one is written first.
   After each the card is asked whether it can be found nearer to the beginning as well: some cards hide their sector 0 when they begin anew.
3. **32 MB more** are written to other places, for 12 seconds at most, so that no such memory has the marks any longer.
4. **They are read**, the first one first, and what was in their places before is written there again. If one is gone, the end lies between it
   and the last one that is there.
5. If so, 2 to 4 are done once more, with a dozen places between these two, and the page says how much there is, a tenth too little at most.

On a card that is checked all this comes only where no file is, and `room()` looks for such places in the table of used clusters. A place may be
a part of a file nevertheless, if the card begins anew and hides it. That is why each mark is taken back, the last one first, also if somebody
presses **Back** or something fails. The 32 MB come after it is known where the card begins anew.

What this does not find is a card whose memory for writing is larger than 32 MB. Such ones are not known.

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
- A folder whose path would have more than 255 letters where it is to go is refused before anything is done. If it gets a number, as there is one of
  its name, its name is made that much shorter.
- The player's own storage cannot be formatted.

## Memory

| | Code and constants | Variables |
|---|---|---|
| `files.c`, what is always there | 6,048 bytes of 6,144 | 13,800 |
| .. the part for storages, or that for folders | 3,716 or 4,604, of 4,608 | |
| `fileask.c` | 7,564 of 10,752 | 5,260 |
| `filejob.c`, with its part of `fs.c` | 10,728 | 8,660 |
| `nameapp.c` | 6,440 | 7,136 |
| `namejob.c` | 10,524 of 10,752 | 13,784 of 14,000 |
| `card.c` | 10,276 | 11,120 |

Stack: at most 1.8 KB from any of the six down to `player_fill()`, 1.6 KB to the drivers of the storages.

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

`python3 sim/rename_test.py [part of a name]...` does the same for new names. It types them with the buttons of the player, on every file
system, and knows the page of letters by its own rules.

- **Cuts** after every write, also while alarms and lists follow a name or a move; each transfer fails once.
- **Lists:** more than a hundred ways to write a path, and lists at random, with new names and with moves, also of the lists themselves.
  `lists_test.py` says which song each line has led to before and leads to afterwards.
- **What goes with it:** the song that plays, without a gap; places in recordings, films and books, and after a move to the other storage;
  lyrics; recordings with their marks, EPUBs with their text.
- **What comes in between:** an alarm, another card, none, a full one, a locked one.

`FULL=1` cuts after every write instead of some, and copies a file of 4.6 GB for real. `PICTURES=folder` keeps a picture of every page.

Steps of the simulator for this: `pull:N` pulls the card out at the Nth write, `until:text=...` waits for something, `tap:MS` presses Back for a
moment while the player is busy, `fake:N` is a card that begins anew after N sectors, `lost:N` one that loses what comes behind N, and with
`KEEP=N` it still gives back the last N sectors that were written (`HIDE=1`: sector 0 does not show itself again), `readonly:2` is a locked one;
`sim IMAGE mend` does only what a start would, `sim IMAGE name PATH NEW` gives a new name without any screens, and `move PATH FOLDER` moves
something; `BOTHLOG=file` takes down the writes to both storages, `NOPROGRAM=10+n` makes program n unreadable, and `NOPART=n` the part of `files.c` that is read as the nth.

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
