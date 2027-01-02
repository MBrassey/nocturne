# Playlists, favorites, lyrics

- [Reading a text](#reading-a-text) · [Finding the songs](#finding-the-songs) · [Showing and playing](#showing-and-playing) ·
  [Songs from anywhere](#songs-from-anywhere-one-after-another) · [What counts](#what-counts) · [The next folder](#the-next-folder)
- [Favorites](#favorites) · [Lyrics](#lyrics) · [Deleting a song](#deleting-a-song) · [Memory](#memory) · [Tests](#tests) ·
  [On a real player](#on-a-real-player)
- What it does: [the manual](../MANUAL.md#favorites-playlists-lyrics)

| File | |
|---|---|
| `os/src/lists.c`, `lists.h` | reads text of any kind; reads playlists and finds their songs; the favorites |
| `os/src/lyrics.c`, `lyrics.h` | which line is to be seen now |
| `os/src/library.c` | shows a playlist as a folder (`K_LIST`, `loose == LISTED`), and plays through it (`pick_listed()`) |
| `os/src/shell/` | `choices.c`: the rows of the song's menu; `playing.c`: `play_from()`, and deleting a song; `rows.c`: the title above them |
| `os/src/files.c` | `open_list()`: plays a playlist from its first song on that is there |
| `sim/lists_test.py`, `sim/lyrics_test.py` | the tests; `sim/cards.py` makes their cards and songs, `sim/texts.c` calls the readers directly |

## Reading a text

Nothing of a list is kept in memory, so it may be of any length: it is read again from its start whenever something of it is needed. The
same goes for lyrics. The text lies in the drawing buffer meanwhile (`WORK`, `lists.h`); so nothing may be drawn between reading a line
and using it. It is read sector by sector, with a turn for the music after each.

`text_line()` gives the lines as UTF-8, whatever they were: UTF-8, UTF-16 with its mark at the start, or Windows-1252, which is assumed for each
character that is no UTF-8. The sign for a letter that was lost (U+FFFD) is one itself: some programs leave it in the names of files. `\` becomes
`/`. Of a line of more than 1 KB the end counts, as the name of the song is there. After 4 MB a text is over.

## Finding the songs

`list_next()` takes every line for a song that ends like one and is no comment. Where it is, `list_find()` tries in this order, without
regard to capital letters:

1. the whole path: as it is if it begins with `/` (the card) or `1:/` (the player), otherwise seen from the folder of the list;
2. the same from the top and from Music of both storages, first of the one with the list;
3. the path without its first folder, then without its second, and so on; of a path with more than twelve the last twelve.

The part that was left out for one song is tried first with the next, so that a list from a computer costs one attempt per song.

Some programs write paths like web addresses, `A%20B.mp3`. But a file may also be called just like that, and what the player writes itself has
every name as it is. So each of these ends is tried as it stands in the list first, and then with the letters that such codes stand for
(`list_letters()`). A shorter end never counts before both of them: else `A/%41/1.mp3` would lead to a `1.mp3` beside the list.

When something gets a new name in Files or in the Recorder's list, every list that leads to it is [written anew](files.md#new-names).

## Showing and playing

Lists come after the songs of a folder, at the top after the folders. Of each on show, up to 16 songs are looked for, for a second per page at
most; one of which none is there has no row (`list_worth()`). A longer list, or one that there was no time for, is shown without that. An
opened list is shown in pages of 27 entries. Songs that are not there have no row, but they count: "3 / 25" are places in the file.

The list that plays is `play_list` ("" = none), and `np_idx` the place in it. `play_from()` sets it, and `play_request()` for a song from
anywhere else ends it. It is read again for each new song. When it has become longer or shorter, the place is looked up anew: the entry
with the name of the song that is nearest to the old place. If the list is gone, or without a song, the music goes on in the folder of the
song.

When the song that plays leaves its list or its folder, those behind it move up: the next one gets its number, and a shuffled order still
plays each of the others once.

The [settings file](storage.md#settings) has the place and the list behind the end of the folder's name, where older versions had zeros
and do not look. There is room for 244 letters of folder and list together. If they need more, or without a place for that file, only the
song is remembered: in the clock's registers, by the upper 23 bits of `song_sum()`, for which `song_find()` goes through the folders.
Each time a storage is started `settings_load()` looks whether the song or recording is still there. If a computer has moved or deleted it,
Home offers none.

## Songs from anywhere, one after another

A program that has found songs (an artist's, the results of a search) writes their paths into a list and has it played:

```c
#include "app.h"     /* play_from() */
#include "library.h" /* own_file() */
#include "lists.h"   /* QUEUE */

/* in the player itself, or on the card; 0 = nowhere */
const char *to = own_file(QUEUE);
if (to && f_open(&f, to, FA_WRITE | FA_CREATE_ALWAYS) == FR_OK
    && f_sync(&f) == FR_OK) { /* it can really be written */
	/* For each song its path with the drive, and '\n': "1:/Music/A/B.mp3", or "/Music/C.mp3"
	 * on the card. player_fill() after each f_write(), so that the song that plays goes on. */
	f_close(&f);
	/* from song n on, 0 = the first. It gives 0 if that one is not there */
	play_from(own_file(QUEUE), n);
} else { /* only in memory: MOST_WAITING songs, or more of them while they play */
	waiting.n = 0;
	/* for each song, by its folder and its name: */
	waiting.song[(uint8_t)waiting.n++] = song_sum(dir, name);
	play_from(IN_MEMORY, n);
}
```

The order, shuffle, repeat, the number, a song that is missing, and going on after switching off work as with any playlist. The queue is
not shown in Music, as its name begins with a dot. `play_from()` works with any other list as well. When the program has closed, the
playing screen opens with the first sound. [The Library](library.md#what-plays) does all of this.

**A queue in memory** needs no file, but it lasts only until the player is switched off. It has sums in place of paths, so before each
song the folders are gone through until one has that sum: a quarter of a second with 1,000 songs, two with 8,000, ten at most, and twelve
folders deep, as Find music does. Two songs with the same sum are to be expected in one of ten thousand queues out of 3,000 songs; then
the first of them plays.

In the simulator, `queue:2=/Music/a.mp3|1:/Music/b.mp3` does the same as a program would.

## What counts

`belongs()` in `library.c` says of each entry of a folder whether it belongs into a list of this kind. Music, the Library, Play all, the
way to the next folder, the search for the last song, Photos, Videos and Books all ask it, through `next_entry()`.

- At the top of a storage, the folders of the programs and those that phones and cameras make are only looked through for what they are
  made for. They stand in `known[]`, with a bit for each kind. Whoever makes a new folder at the top adds it there. Folders of any other
  name are looked through for everything.
- `.mp4`, `.m4v` and `.mov` may hold sound only, but mostly they are films. So they are songs only below `/Music`. `music_in(folder)` is
  the kind to ask for when songs are wanted.
- Hidden files and names that begin with a dot are in no list.

## The next folder

Without a list and without Repeat, `folder_on()` in `library.c` leads on when all songs of a folder were played: first to the folders
inside it, then to those beside it, in the order in which Music shows them. Next and Previous go the same way. Each folder is shuffled by
itself. After the last folder it is quiet.

- It walks from where the song lies, always by `pick()`, which then looks for folders in place of songs (`folders`). Nothing is remembered
  on the way but the path in `play_dir` and `play_name`.
- At the top, the folders of both storages are gone through together, as Music shows them. The songs beside them count as the first
  folder. Folders in the root that have a place of their own, or that phones and cameras make, are left out. But from a song in `Books`
  on, one folder leads to the next in there, so an audiobook goes on.
- **It passes by what has no songs.** A folder at the top gets two seconds for that, all of them together eight. Without a song by then,
  or without its card, both variables are as they were, and the music ends.
- Only a song that could be heard leads on: a folder full of damaged files does not go through the whole card. `Can't play file` stands
  there, and the music stops.

Memos are not among them, and neither is a folder whose card is out: it may come back.

## Favorites

`Favorites.m3u8` lies where [`own_file()`](storage.md#what-the-player-remembers) says, one path a line; or on the card if there is one and
none in the player. If a card has taken the player's place, it is the other way round: a new song goes into the list on the card, which counts
from then on.

- **Changed in place:** a new song is written behind the end, and one that is taken out gets a `#` in place of the first letter of its
  line, which makes it a comment. So there is no moment at which a list could be lost, no second file, and one change writes two or three
  sectors, however long the list is. The power may go away after any of them: then the list is as before or as wanted.
- **The exception is exFAT:** there the length of a file and its check sum lie 32 bytes apart. If a sector ends just between them, which
  depends on what else is in the folder (one place of 16), and the power goes away between these two writes, the file cannot be opened any
  more.
- **When:** the key only sets `fav_due`. `settings_save()` does the rest (`fav_save()`), unless `save_later()` puts it off, as it does
  with the settings themselves. At the latest it happens when the song ends, before `play_name` changes.

## Lyrics

`look(t)` goes through the file and remembers the last line that begins before `t`, from when it is shown and until when. `lyrics_tick()`
is called with each piece of sound, and looks again only when the time has left that span; so winding needs nothing special.

- **Understood** are `[mm:ss]`, `[mm:ss.xx]` and `[mm:ss:xx]`, several times before one line, lines in any order, `[offset:]`, and lines
  without times: those share the length of the song. Of two lines with the same time the first counts.
- **On the screen** a line of up to 255 bytes takes the place of the title. It stands still at first and at last and moves in between,
  over the time until the next line. The title is there for the first three seconds, and again when a line is ten seconds old.

## Deleting a song

`can_go` says whether there is such a row: for songs on the card, and for those in the player once `nand_writable()`. After the question
`doomed` is set, and the song ended like with **Next**. `run_player()` deletes the file before it chooses the next one, as the player has
it open until then, and counts `store_rev` up: the Library knows songs by their place in the folder. The question closes itself when the
song it was about has ended.

## Memory

| | Bytes |
|---|---|
| Code and constants, always there | about 4,500 |
| Variables, always there (`EXTRA`) | 1,280: most of them for the line and the paths of the lyrics (888) and of the list that plays (256) |
| Drawing buffer, while a text is read | 3,844 (`struct work`) |
| Stack, from the main loop down to the driver of the player's own storage | 1,520 at most |

Reading takes about 95 instructions a byte: a second for a list of 10,000 songs, besides what the storage needs.

## Tests

| | |
|---|---|
| `lists` | the usual ways through lists and favorites; thousands of damaged and hostile lists, compared with a second reader in Python; lists that change, vanish or lose the song that plays, in all combinations of shuffle and repeat, on both storages; the power lost after every sector that a change of the favorites writes, on FAT16, FAT32 and exFAT; a storage that is full, protected, pulled out or slow; a list of 10,000 songs beside a song that needs all there is, without a gap; random keys while cards come and go |
| `lyrics` | each line against the time at which it has to come, also while winding and after switching on; damaged files |

`tools/test.sh lists lyrics` runs both.

## On a real player

- A list of some thousand songs on a slow card: how long until it is open, and is there a gap in an MP3 with 320 kbit/s meanwhile?
- Put a song into the favorites and take it out again while it plays, ten times in a row; then read `Favorites.m3u8` on a computer.
- Delete a song on a card while it plays, with and without shuffle; "stack never used" in `tools/player.py report` afterwards: not below 3,000.
- Lyrics by ear, with an MP3 of variable bitrate, too: after winding and after switching on they may be up to a second late.
- The signs of the lists, the heart and the bin on the real display.
