# Library (Find music)

- [Numbers in place of names](#numbers-in-place-of-names) · [Every row of a long list](#every-row-of-a-long-list) ·
  [Three parts](#three-parts) · [The file](#the-file) · [Large collections](#large-collections) · [Beside the music](#beside-the-music) ·
  [What plays](#what-plays)
- [Tags](#tags) · [For other programs](#for-other-programs) · [Memory and time](#memory-and-time) · [Tests](#tests) ·
  [On a real player](#on-a-real-player)
- What it does: [the manual](../MANUAL.md#find-a-song)

In the sources the program is called `Library`; the listener knows it as **Find music**, in More, in Music and on its first page.

| File | |
|---|---|
| `os/src/libapp.c` | the program (`app.h`): lists, buttons, what plays |
| `os/src/libindex.h` | what there is: the tables in memory |
| `os/src/libfind.h` | where it is: from a song's number to its file, and the walk through all folders |
| `os/src/libtags.h` | what it is called: names in each kind of file |
| `os/src/libfile.h` | the file that keeps the names |
| `os/src/libpage.h`, `os/src/libname.h` | a page with its rows and letters, and how the names of songs are told: for both programs |
| `os/src/bigapp.c` | the program for [large collections](#large-collections), with `bigtabs.h` (its files), `bigread.h` (reads them), `bigwalk.h` (all folders), `bigout.h`, `bigmake.h` and `bigjoin.h` (the tables) |
| `tools/findmusic.py` | the same files, made by a computer |
| `os/src/fs.c` | beside FatFs: opens a file from the folder's entry that was read last, and goes to a place in a folder. Looking for a path anew takes longer in a large folder than reading the names |
| `name_key()` in `library.c` | the order of names, as bytes |
| `id3_tag()`, `text_of()` in `tags.c` | ID3v2, for the song that plays and for the Library |
| `sim/library_test.py`, `sim/names_test.py`, `sim/large_test.py` | tests; `sim/tagged.py` writes the tags for them |

The headers are parts of the programs, except that `libtags.h` is tested by itself, too (`sim/names.c`). What follows is about `libapp.c`,
for collections that fit into memory; [the other program](#large-collections) begins where that one ends.

## Numbers in place of names

There are 14,000 bytes for everything, so no name stays in memory. Songs and folders are numbered as they are met, going through both
storages level by level. For each folder `FOLDERS` has one or two bytes, which say how many songs and folders are in it; `PLACES` has the
place in its folder of every 32nd song. That is enough to find song *n* again: `holder()` adds up, `enter()` opens the folder,
`reach()` reads on from the nearest known place. A song costs 0.2 bytes that way.

`ARTIST`, `ALBUM`, `GENRE` and `TITLE` are sorted tables. An entry is a number and the first letters of the name's key, 8 at first. For a
title the number is its song. For the others it is a sum of the whole name; the song they are read from is the first one that has them.
The sum has 23 bits, so of two artists or albums with the same first letters one pair in 8 million is taken for one and the same. With
close to a thousand of them there is only room for 15 bits (`ix.wide`), and it is one in 33,000.

Which songs belong to what is said by the `runs`: four bytes for songs in a row with the same artist, album and genre, which is an album
in most cases. The rows on show, five at a time, read their names from the storage.

`struct index` has 10,480 bytes for all of that. When they are full, `room()` takes titles away from the end (`shed()`). At least 60 of
them stay; then the table with the longest keys loses a letter.

| Songs | Artists, albums | Titles in memory | Letters of a key |
|---|---|---|---|
| 185 | 8, 16 | 185, all | 8 |
| 1,000 | 42, 84 | 838 | 8 |
| 2,400 | 100, 200 | 597 | 8 |
| 4,000 | 181, 364 | 246 | 8 |
| 8,000 | 362, 728 | 46 | 4 |

## Every row of a long list

What stands in an artist, an album, a genre and in Search is another table, `LIST`. `collect()` makes it anew from all songs, with one
look at the names of each. If not all of it has room, `LIST` is a window: it has the entries around the highlighted one, and `ix.out` says
how many are missing before and behind them. So the number of rows and the place in the list are always known. **Songs** begins with the
table `TITLE`, which is there at once, and goes on in `LIST` where that one ends.

The highlighted entry is known by its letters and number (`pivot`, `number` in `struct view`), not by its row: rows may come in before it
at any time. A button says where to go: to a row (`my.to`), or to the first entry from some letters on, which is how **Next** gets to a
letter that is not in memory. `refresh()` then does what is needed for that, 30 ms at a time, and until it is done the old rows stay on
show. If a button leads to another page, the page before stays whole as long as that takes, with the light on its row: `my.seen` is what is
on show, `my.v` what is asked for, and `turn()` makes them the same. After 0.3 s the last line says so (`SLOW`). A row whose names have not
been read yet is empty, so no button can lead to what was in its place before.

A button that comes before the page is to be seen waits for that (`my.later`): so none counts for a page that nobody has seen, and buttons
one after the other cannot keep a page from being drawn. If one waits already, the next one is lost, but **Back** never waits, and what
waited before it does not count any more.

When a storage has come or gone, or a song was deleted, all entries get other numbers while the songs are read again. An album's page
would be empty as long as that takes. So `leave()` puts the list on show from which it was opened, and writes the sums of its artist,
album and genre into the page's own `struct view`. When all songs are known `come_back()` finds the page by these sums and shows it with
the same rows in sight; if nothing is left in it, the one before it. In **Songs** and in Search the row counts after a song was deleted:
the next one has taken its place. A button that comes earlier ends that (`my.deep`): nobody is taken away from where they have gone.

A list is drawn from just above its first row on (`LIST_Y`), so not with the title line. That one is drawn by itself when a minute or a
message is over, and the light must never lie in it, as nobody would draw over that. So from the letters of Search the light does not glide
down to the rows. With `REDRAW=1` the simulator finds such a place in any program.

Entries with the same letters are in the order in which they were found. `settle()` puts them right, one at a time, by their whole names,
and marks them (`DONE`). `refresh()` does that first for the rows that are about to be shown, so nobody sees them change places; if it
takes longer than 0.3 s (`EXACT`), or a button waits, they are shown as they are. All others follow while there is nothing else to do, and
it is kept in the file.

## Three parts

The program is larger than its place in memory. What is always needed lies in front. Behind it, in 1,944 bytes, three parts take turns:
`TAGS` reads the names of a song, `RARE` begins a list, plays and writes things down, and `PAGE` has what else is on a page besides rows.
`part()` brings one of them: 2 to 4 pages of the player's storage, close to 7 ms each. A function that others call is marked `PART()`, one
that only its own part uses `ALSO()`. In the simulator all of them are there, but `HERE()` stops if a part is used that would not be. What
a part calls must not bring in another one, or nothing would be left to go back to: `tools/test_parts.py` finds that in the compiled files.

The shell may draw the page at any time, and nothing can be loaded in the middle of that. So `PAGE` is brought before, by `be_ready()`:
after each button and `tick()`, if `special()` says that this page has something of it.

The constants lie behind the variables, where no program can run and the storage cannot write to. They and the parts come by way of
`strip` (`gfx.h`), as the storage gives only whole blocks of 512 bytes.

## The file

`LIBRARY.IDX` lies where [`own_file()`](storage.md#what-the-player-remembers) says. If it can only be read, songs that are new are read anew each
time; without it all works, but takes as long as the first time.

- It begins with `struct index`, as it was in memory: that is all it takes to show everything at once.
- From `NOTES` on, one behind the other, are the names of each song that was ever read (`struct tag`). `mark` is a sum of its path, size
  and date.

After opening, and when a storage has changed or a song was deleted, a walk through all folders adds up these marks. If the sum is the same
as in the file, that was all: with a thousand songs 0.3 s. If it is not, or other storages are in, the tables are made anew from the
notes, and only songs without one are read. As notes follow each other like the songs, the next one is nearly always right behind the last
(`struct spot`). Others are looked for only as long as notes that were found have paid for it (`credit`).

When reading fails, `diskio.c` starts the card anew, and FatFs then takes no file and no folder that was open. That may have been anybody: while the names of one
song are read, the one that plays reads on, and may have a place that nobody can read. What was just found out is worth nothing then, and no error says so. So
`names()` asks at the end whether its file is still open. If not, `once_more()` goes back to the same entry of the same folder, and the names are read again
(`learn()`). A song that cannot be read twice itself is not tried any more (`never`): it goes by the name of its file, and its note says so, too.

If all of that fails the sum in the file becomes a wrong one, so all is made anew the next time. That also counts for the names that `settle()` reads again: the
card may be out for a moment, too shortly for anybody to notice, and the order is not right then.

Tables and notes have sums. What was damaged or half written when the power went is not used, and read again from the songs. The sums
begin with `FORMAT`: whoever changes one of the structures, `name_key()` or the meaning of tags counts it up, and files from before are
not used.

A write takes a whole page of the player's storage, 10 to 40 ms, however short it is. So notes are collected in `strip` (`gfx.h`), which
is free while nothing is drawn, and written 1 to 3 KB at a time. While something can be heard nothing is written to a card, and nothing to
the player's storage if a write could take a second or two (`nand_due()`); names that could not be kept are read again the next time. When
the file has more than 3 MB, it is begun anew.

## Large collections

With more than 2,000 songs (`LARGE_FROM`) the tables no longer fit into memory well, nor with more than about a thousand artists or albums.
Then `libapp.c` opens another program, `bigapp.c`: the listener sees the same pages. Its tables lie on the card, in files, sorted, and what
is on show is a small part of them. So nothing there has a limit but the card, and a page of a million songs opens as quickly as one of ten.

`hand_over()` decides that whenever Find music is opened. If the notes (below) are on the card, the other program is the right one:
`forget()` looks for them first, and then `LIBRARY.IDX` is not even opened. If nothing is known yet, `libapp.c` begins at once, so that a
few songs are there as quickly as ever. When it meets more than 2,000 songs, or a thousand folders, or too many names, it leaves an empty
file of notes as a sign, and the other program goes on, with the light on the same row (`walked()`). All folders beside each other come
before those inside them, so with a large collection that is before the first song.

The other program reads everything anew, and has nothing to show for two seconds. So while somebody is in a list with songs `libapp.c` does
not hand over: that list goes on growing, as far as there is room, and the other one begins when the first page is on show again (`turn()`).
A list that is still empty goes on in the other program.

If the card cannot be written and has no such files, or has no room for them, `libapp.c` does what it can (`PAGE_ALONE`). And when most of a
large collection is gone, so that no more than 1,000 songs and 500 names are left, the files are deleted, and all is in memory again
(`PAGE_FEW`).

Versions before had all songs in `LIBRARY.IDX`, 32,000 at most. With up to 2,000 it is used as it is. With more nothing is taken from there:
the songs are read once more, and the file stays where it is.

### Its files

| | | bytes for a song |
|---|---|---|
| `A02OS.SNG` | the notes: what each song says about itself, one behind the other as they were read. Nothing in this file ever changes, and what is new comes to its end. The place of a note is the number of its song, everywhere (`ref`) | 125 |
| `A02OS.WK1`, `WK2` | the walk: all songs that are there, folder by folder, as one meets them. For each a sum of its name, folder, size and date (`mark`), and its number | 8 |
| `A02OS.LS1`, `LS2`, `LS3` | the tables, sorted, `enum` in `bigtabs.h` | 145 |

They lie on the card even if the player's own storage can be written: they belong to its songs, and there is room. Songs of the player's own
storage are in them, too, and are read once for each card.

New tables are written beside those in use, and need a third file while they are made. The files take turns, and so do the two for the walk:
each has a number in its head, one more than the one before, and the newest that is complete is in use. The power may go at any moment, and
nothing of the listener's may be damaged by that, whatever is written later. So

- no file is ever renamed: `f_rename()` has two names for the same clusters for a moment;
- none is made shorter: on exFAT the clusters behind the new end are free before the folder has the new length. A walk ends with an entry
  without a note, and the head of the tables says how long they are. What is behind that is from before, and the next ones are written over
  it;
- the names are short and in capitals: each is one entry of the folder, there or not there.

The tables: the numbers of all songs, in order; the folders by the sums of their paths; the names of artists, albums and genres, 128 bytes
each, and the first 28 bytes of the titles, by their keys (`name_key()`). A name's place in there is its number. Then come the songs, three
times: by artist and album, by album, and by genre, artist and album, as these numbers, 3 bytes each, and the number of the title. Behind
each of these are the places where another name begins. At the end is each word of each name, for Search. An entry never lies in two
sectors, and numbers have their first byte first: so `memcmp()` is all it takes to sort them, and to find one by halving (`edge()`).

An album is known by its name and `owner`: a sum of the band in its tags, or else of the artist of its first song in that folder. So the
greatest hits of two bands are two albums, and one with many artists is a single one.

### Going through the folders

`walk_on()` meets the songs in the order in which they lie on the card, and compares each with the last walk. Where that has the same mark
nothing is read and nothing written, so a collection of 200,000 songs is looked through as quickly as its folders can be read. What comes
behind the end of the last walk is added there: that is why the first reading can be left at any time, and goes on where it was. If
something differs before, a second walk is begun with what was the same up to there, and the songs that it meets are looked for in the first
one, in the same folder. The second one counts when it is complete.

A song keeps its note as long as it comes behind the same one. If it does not, because the one before it is gone, new, or has another note
itself, its album may have another `owner` now. Then it gets another note, too, which is made from the old one, not from the song.

A mark leaves out the hours of a date, as FAT keeps the local time: a card that was in a computer in another part of the world has the same
songs. A note is on the card before the walk that has its number, and both before the tables.

Notes of songs that are gone stay in the file. When there are four times as many as are needed, and 4 MB more, all files are deleted, and
everything is read once more.

### Making the tables

`make_on()` goes through the notes and puts what it needs of each song into 9 KB of memory. When that is full it is sorted and written as a
piece. Then up to eight pieces are merged into one, until one is left: three passes for 200,000 songs. The names come first. Artists and
albums mostly are alike for many songs in a row, so one entry for each such stretch is enough (`STRETCHES`), and the three tables of songs
get the numbers of their names from a second pass over the stretches, sorted by songs, in step with the notes. The state (`struct made`) is
in the first sector of the file after each pass: so this, too, goes on where it was left.

Meanwhile there is something to look at. After the first 500 songs, and each time there are eight times as many, tables are made of those
that are known by then. The last line says how many songs there are so far, or how much is sorted: twice a second, and in
between that number stays, whatever else is drawn. New tables bring their page with them at once.

### New songs and deleted ones

All that would take minutes with 200,000 songs for one new album. So `join_on()` first compares the numbers of the songs in the old tables
with the new ones (`who()`). If no more than 600 are new and 200 gone, `make_on()` makes small tables of the new ones only, and then the old
tables are read once from the beginning to the end, together with the small ones: what is gone is left out, what is new comes in between,
and the numbers of names behind them change. These changes are few enough to be kept in memory (`name_now()`). The result is the same to the
last byte as if all had been made at once.

### What the pages do

An entry of a view (`struct view`) is known by the first song in it. So a page finds its place again when there are other tables (`renew()`,
`find_again()`): the light stays on the same artist, album or song. A list has all its rows at once; **Next** finds the next letter by
halving. In a genre the songs are in the order of artists and albums; `libapp.c` has them by album. Search takes up to 11 letters. What it
finds comes in the order of the word that begins like this, as that is how its table lies there: `libapp.c` has these in the order of names.

**Play all** on the page of an artist or a genre leads to the page with all these songs, and plays it. Now playing lies over that page, so
whoever comes back finds the list that plays (`open_row()`).

If a page meets a song whose note is not there, something in the files is damaged. Then the tables are made anew, once (`my.hurt`), and a
note that cannot be read has all songs read again the next time. A number from a file is never a place in memory before it was looked at: a
record that cannot be is left out of new tables (`take_in()`), and small ones that say such a thing are not joined (`in_list()`).

If a transfer fails, or the card refuses to write, `diskio.c` starts it anew, and FatFs then takes none of the files that were open. That
may happen to somebody else, such as Now playing when it keeps the settings. So `tick()` looks whether the files are still good (`sound()`)
and opens them again; the pages stay where they are, and a second later what was being made goes on from the last state on the card. When
that fails four times in a row it tries again once a second only: each time takes a card that does not answer a fifth of a second, and the
light would no longer follow the buttons. Work that fails three times is given up: the tables of before stay in use, and the last line says
that the card is full or cannot be written.

Some cards have a place that nobody can read any more. If that is where a song says what it is called, or in the middle of a folder, each walk would end there.
So the walk counts how often in a row reading has failed at the same song, or at the same entry of a folder (`failed()`). The third time the place comes onto a
short list, and the next walk leaves it out (`hopeless()`): the song goes by the name of its file, and has its note on the card at once, so that nobody asks it
again. Of the folder the songs behind that place are missing. Whenever a place has come onto the list, or the walk has come further than before, the three tries
begin anew: it goes on for as long as that helps, and no longer. If it was the song that plays which could not be read (`song.unread`), that is no try at all:
the player goes on behind such a place, and so does this.

The program has four parts that take turns, like the [three of the other one](#three-parts): `PAGE`, `TAGS` with `bigwalk.h` and
`libtags.h`, `MAKE` and `JOIN`, 5,120 bytes each at most.

### On a computer

`tools/findmusic.py` writes the same files, byte for byte, in much less time: `nocturne add` does so when songs came onto a card in the
computer, and `nocturne lists` for any card. Names that the files on the card have already are taken from there, and only other songs are
opened. Songs in the player itself cannot be seen by a computer that has its card, so what the files say about them stays. Afterwards the
player goes through all folders as always, finds the same marks, and has nothing to read. `large_test.py` compares both, for each case.

## Beside the music

The player reads, decodes and queues a song piece by piece and calls `tick()` after each piece. What is queued lasts for a tenth of a
second at most. `wdt_feed()` goes on decoding when something takes longer, but the end of a song needs the player itself, and so does the
beginning of the next one: whoever keeps it waiting for longer makes a gap there. So this holds for one `tick()` together with the button
that follows it:

- It reads for 30 ms (`early()`), or it draws, not both. `paint()` leaves the drawing to the next `tick()` if something has come before
  it; `my.due` is the line from which on something else is to be seen.
- Everything is done in small steps: `step()` looks at one entry of a folder, `pass_step()` at one song for the list on show, `settle()`
  puts one name in its place. What `refresh()` had no time for comes in the next `tick()`.
- A list on show is never made anew because artists or albums have other places in their tables now: `renumber()` moves its entries, too.
- A button waits until the last one's page has been seen (above). So a slow card makes one that is held slower, and does not leave it
  behind.

Whatever reads calls `player_fill()` in between. The FIL and DIR of the Library are its own, but FatFs has only one window for all:
`f_found()` reads the folder's sector again if the player has read something else since.

In the simulator the player waits 113 ms at most, for a whole screen, whose drawing alone takes 99 there; on a card that takes 4 ms for
each access 178 ms. `away:N` in a test stops if it was longer than N, and `AWAY=N GAPLOG=1` tells what the time went to, in any program.

The shell calls `tick()` for this program also behind Now playing and with a dark screen (`ticks()`), or the rest of what is to be played
would not be written. [There](../DEVELOPING.md#parts-read-when-needed) its code is only in memory while it has something to do, which
`done()` says in `app_works`: 2 if it is soon, for the rest of that list or because a storage has changed or a song is gone, and 1 for what
has time until nobody looks, in the dark or during a pause: reading songs, and writing down what was read.

## What plays

A program's memory is gone once it closes. So the list goes into a file, one path to a line, and `play_from()` plays it
[like any playlist](lists.md#songs-from-anywhere-one-after-another). `play()` is the only place that knows about it. The song that was
chosen and those before it are written at once, the others in `tick()`, 2 KB at a time (`queue()`), 40 to 100 songs a second. The player
finds what was there at the last `f_sync()`. That takes as long as the writing itself, so it comes when there is twice as much as at the
last one, and at the end. If the Library is left meanwhile, it writes up to 40 KB more (`finish()`): that makes hours of music. More than
1,000 songs would take too long, as the player reads the list again for each song.

If neither storage can be written, the songs wait in memory until the player is switched off (`waiting` in `lists.h`): not their paths but
sums of them (`song_sum()`), up to 256. For each one that is to play the folders of both storages are looked through, first the one of
the song before.

A card is written while the song that was chosen plays from it. MP3 with 320 kbit/s goes on without a gap even if each write takes 60 ms.
FLAC with 96 kHz and 24 bits does so on ordinary cards; on one as slow as that, or one that stops for a quarter of a second now and then,
it has gaps as long as the list is written.

## Tags

`names()` leaves the first name of each kind that says something in `tag`. Everything is read through `excerpt_at()`: it has a window of
2 KB, knows how long the file is, and allows 200 reads, so a file with endless loops comes to an end. Pictures are skipped.

What a tag calls a field (`TPE2`, `aART`, `ALBUMARTIST`, `WM/AlbumArtist`) is compared by 13 bits made of its letters; `names_test.py`
checks that no other name in use has the same ones. Texts may be Latin-1, UTF-16 or UTF-8, and `tag_text()` takes what cannot be UTF-8
for Latin-1.

## For other programs

| | |
|---|---|
| `app_jump(text)` | shows it in the title line for a moment, as the letters are here |
| `app_next = NEXT_MUSIC` | Music's folders come when the program ends |
| `ui_row()` | a label that is too long runs in the highlighted row of a program, too (`ui_runs`) |
| `ui_middle()` | a line in the middle of the display; one that is too long runs |
| `scroll_bar()`, `sounding()`, `play_request()` | as the shell uses them |
| `fs.h` | files and folders by their entry |

## Memory and time

| | bytes | at most |
|---|---|---|
| What is always there of the program, with its head | 8,748 | 8,808 |
| Its three parts: `TAGS`, `RARE`, `PAGE` | 1,944, 1,924, 1,784 | 1,944 each |
| Its constants, behind the variables | 796 | 896 |
| Its variables | 13,036 | 13,104 |
| Stack from `main()` on, with all that draws for it, where the decoder comes on top | 2,656 | 3,072 |
| Its own functions alone | 752 | |
| Always there, only code | about 950 | |

The program for large collections:

| | bytes | at most |
|---|---|---|
| What is always there of it, with its head | 5,600 | 5,632 |
| Its four parts: `PAGE`, `TAGS`, `MAKE`, `JOIN` | 4,372, 5,060, 4,632, 4,028 | 5,120 each |
| Its constants, behind the variables | 884 | 1,440 |
| Its variables, 9,216 of them for what is being read or made | 11,932 | 12,560 |
| Stack | not more than the other one | |

Always there are `name_key()` (332 bytes), `f_found()` (216), 124 more for ID3 tags in any file, and a few lines of the shell. The program
is close to its limit: whoever adds something has to look at `os/parts/libapp*.bin`. What all its parts need and what is seldom called may lie
with the system (`OUTSIDE`: 272 bytes, in room that lay idle there).

While the player's own storage is written, `nand_write()` puts a page together in 16 KB of the stack. The player knows how much is left
and decodes nothing on top of that.

In the simulator, where a storage takes 1 ms for each access and 60 µs for each sector, in seconds:

| Songs | First one there | All there | In exact order | The next time | Compared | File |
|---|---|---|---|---|---|---|
| 1 | 0.1 | 0.1 | 0.1 | 0.05 | 0.05 | 12 KB |
| 185 | 0.1 | 0.5 | 0.8 | 0.05 | 0.1 | 31 KB |
| 1,000 in 84 folders | 0.1 | 2.2 | 5.9 | 0.05 | 0.3 | 115 KB |
| 1,000 in one folder | 0.1 | 1.8 | 4.7 | 0.05 | 0.05 | 117 KB |
| 2,400 in 200 folders | 0.1 | 5.2 | 8.9 | 0.05 | 0.7 | 268 KB |
| 8,000 in 728 folders | 0.1 | 19 | 36 | 0.05 | 2.8 | 835 KB |

The large ones, on a card of 2 TB, with everything that was measured on the player: a card at 48 MHz (24 MHz) and
[the processor's part](large.md#a-card-to-try-with).

| Songs | All read | In exact order | The next time | Compared | Files |
|---|---|---|---|---|---|
| 3,000 in 261 folders | 8.1 | 12 (15) | 0.2 | 0.7 (0.9) | 1.3 MB |
| 20,000 in 1,711 folders | 33 | 64 | 0.2 | 3.6 | 8.7 MB |
| 200,000 in 15,000 folders, exFAT | 317 (391) | 746 (869) | 0.2 | 34 (45) | 88 MB |
| 250,000 in 19,000 folders, FAT32 | 397 | 965 | 0.2 | 63 | 105 MB |

The first 500 songs of a large card are in the lists after 2.0 s (2.5). A new album of 12 songs among the 200,000 is there after 97 s: 34 to
find it, and the rest because each table is written once from its beginning to its end. Meanwhile the lists of before are there. Opening one
of 200,000 takes 0.15 s, and a letter in it 0.13 s.

In the first of these two tables the processor's part is missing. Counted in an emulator, with 1.4 cycles for an instruction, it is 0.6 ms
for each song that is read, and 1.3 s for the exact order of 1,000. Its part of a button is 6 ms at most. Until all is in exact order
everything can be used, the rows on show are in theirs, and music comes first.

## Tests

| | |
|---|---|
| `library` | each case with the songs on a card, in the player, or on both. Collections of 0 to 8,000 songs, in folders and in one; names of many scripts; storages that are pulled out, exchanged, full, slow, damaged or cannot be written; the power lost at any moment; music, radio and Bluetooth beside it without a gap; every row of long lists, letter by letter and with a held button; a list that is written to the card of the song that plays, on every kind of file system; random buttons; files that lie. `LONG=1` runs more of the last ones |
| `names` | each kind of tag as programs write it, then a million damaged files |
| `large` | the same collections and storages with the [tables on the card](#large-collections), and each of these files compared with what `tools/findmusic.py` makes of the same songs. Names of any kind; songs that come, go, change and move to another folder; the power lost at any write, a transfer that fails at any moment, a card that takes no more writes; left again and again; full cards; beside songs that take all there is; damaged files |
| `findmusic` | the computer's reader of names against the player's own, with the files of `names` and thousands of damaged ones |

`LARGE=N` tells the simulator from how many songs on the tables lie on the card: 0 always, 100000 never. `sim/big.py` makes a card with
[200,000 songs](large.md#a-card-to-try-with).

In the simulator, `until:done` waits until the Library has nothing left to do, `until:seen` until it has drawn what the last button led
to, and `away:N` is explained [above](#beside-the-music). `LISTS=1` prints each list when it is complete, `LIBDUMP=FILE` writes all of
them to a file when it is closed. `NAND=µs` is how long a reading of the player's storage takes. `LIBSPOIL=N` changes one in N times what
comes from `LIBRARY.IDX` although its sum is right, as if somebody meant harm.

## On a real player

- How long the first reading takes, with the songs in the player and on the slowest card at hand: until "Still finding songs" is gone. If it is
  much more than 3 ms for a song, the table above is too good.
- Music without a gap meanwhile, also FLAC, and also when a song ends just then.
- Pull the card out while it reads, and put another one in.
- Switch off in the middle, by the power menu and by holding **Play** for 30 seconds. The next time all is there again, or read again.
