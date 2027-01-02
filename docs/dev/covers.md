# Covers

- [Parts that take turns](#parts-that-take-turns) · [Whose memory it is](#whose-memory-it-is) ·
  [From the folder to the picture](#from-the-folder-to-the-picture) · [Pictures inside songs](#pictures-inside-songs) ·
  [From the picture to the cover](#from-the-picture-to-the-cover)
- [On the display](#on-the-display) · [The file of covers](#the-file-of-covers) · [Beside the music](#beside-the-music) ·
  [Time and memory](#time-and-memory) · [Tests](#tests)
- What it does: [the manual](../MANUAL.md#covers)

## Parts that take turns

`covers.c` is always in memory: the four covers in sight, drawing them, and what the file of covers knows. `covers_look()` is asked before
anything is drawn: which tiles are in sight, and what is remembered of them. So nothing waits for a cover, and one that is known is there
with the first drawing. The rest is six parts, loaded one at a time (`load.h`) to where the wallpaper lies:

| Part | |
|---|---|
| `coverfind.c` | decides what is next; goes through a folder; finds the picture in a song; learns what a JPEG has |
| `coverjpeg.c`, `covermore.c`, `coverpng.c` | make the cover from JPEG, BMP, PNG |
| `coverkeep.c` | writes it into the file of covers |
| `coverviz.c` | makes none either: it is the [second picture of the music](visualizer.md), on Now playing |

`cover_step()` runs one of them for up to 30 ms at a time between other work, and ends at once when a button is pressed.
`struct cover_part` has a single function; what it returns is the next part, or the tile that is to be drawn again. What they hand to each
other is `struct art` (`covertask.h`) at the end of that place. `coverart.h` begins with a map of all this.

The wallpaper is seen behind the tiles all the same. As long as a part has its place, `style.c` reads the rows it draws from the storage,
those of a strip at a time (`wall_rows()`, `load_sectors()`): a part and what it is at stay there, however often something is drawn. The
next screen that has no covers loads the whole picture again (`draw_screen()` in `shell/screen.c`).

What is about JPEG or PNG and not about the display is shared with [Photos](photos.md): `jpeg.h`, `jpeg_head.h`, `jpeg_data.h`, `jpeg_rows.h`;
`png.h`, `png_head.h`, `png_data.h`, `unpack.h`. What makes a PNG smaller, `png_small.h` and `rgb_small.h`, is there for the covers of
[EPUBs](books.md#covers-of-epubs), too.

## Whose memory it is

Nothing of its own is there for reading and unpacking, so the parts use what others leave free for a moment. Nobody asks them before
taking it back: they look whether what they left there is still theirs.

| Memory | belongs to | the parts have it | how they notice |
|---|---|---|---|
| `art_wall`, 10.5 KB | the wallpaper, or a program | while tiles, a song's cover or its place are on show and no program is there | `covers_drop()` and `wall_back()` (`app.c`) set `cover_part` to 0 |
| `strip`, 5 KB | whoever draws | between two drawings: pieces of the file, tables of a JPEG | its first word is not `MINE` any more (`drawn()`) |
| the free end of the names | the list on show | as long as the same list is on show, if 1.4 KB are free (3 KB for a large cover) | `lists_spare()` gives 0; `folder_rev` has changed |
| `codec_mem`, `codec_more`, `shared_buf`, `more_buf` | the song, the radio, the player's own sounds | only `coverpng.c`, only while `nothing_sounds()` | that is asked before each step, and there are marks at two places |

If the Library, Files or the Recorder is open under Now playing, its code makes room for the parts and its variables stay
([how](../DEVELOPING.md#parts-read-when-needed)). They lie over three of the four covers, so the cover of a song is always the last one.

The simulator takes away the variables of every part that is not loaded and fills them with rubbish before each start; `sim/art.c` does
the same with the memory of the sound when a song begins in the middle of a PNG.

## From the folder to the picture

All pictures that come into question have a number, `nth`, in the order given above: files by their name, then songs, then the same for
each folder inside. On the way a sum is made of the name, size and date of everything that was looked at, up to the picture that was
taken. Both are kept with the cover. So to see whether a remembered cover is still right, the same way is walked again without opening a
single file: the same sum at the same number means that nothing has changed. A new picture, one that is gone, or a song that comes before
the others leads to another sum, and then it is looked for from the beginning.

A folder is read entry by entry (`f_readdir()`), and `f_found()` makes a file of the entry just read, so nothing has to be searched for by
its name. That keeps each step short in folders of thousands. At most 100 songs in each of 16 folders are looked into: the folder itself,
those in it, and those in them.

If a picture is no good, the next one counts, and the folder is read from its beginning for that. So after the fourth the tile keeps its
sign (`art.tries`). An attempt counts when it begins, because it may be any of the parts that finds out what is wrong.

In Photos the tile behind the folders is for the photos beside them: "Others". It has a cover and a number, too (`has_cover()`). For it
only files count, no folders and no `cover.jpg`. At the top they are those of all places for photos, which are gone through one after the
other (`place_on()`), inside a folder those of that folder. Its key has a mark of its own, for there may be a folder called "Others".

## Pictures inside songs

`song_picture()` knows ID3v2.2 to 2.4 (`PIC`, `APIC`), also behind each other and in WAV; `PICTURE` in FLAC; `covr` in MPEG-4;
`WM/Picture` in ASF, in all three lists; `METADATA_BLOCK_PICTURE` in Ogg; `Cover Art` in APEv2, behind the sound of MP3 and APE. The front
cover counts most, then the first picture of all.

`get()` in `coverget.h` gives the bytes of the picture wherever it lies. Two kinds are not in the song as they were: ID3 may have a zero
behind each 0xff ("unsynchronization"), and Ogg has them in letters (base64) with the head of a new page in between every few KB. There
the way to a byte leads over all before it, so places on the way are remembered: seven spread evenly, and where each scan has got to.

Any file comes to an end, and holds nobody up on the way: at most 400 looks at a song and 40 readings for them, which is 60 ms, 64 pieces
a call, 8 blocks of a PNG in a step and 20,000 in a picture (a block may have nothing in it), 80 MB that it unpacks to. In a file that was
broken off the picture ends where the file does.

## From the picture to the cover

- **JPEG:** the scans of a progressive file are read side by side (four pieces of 1 KB), so no coefficients have to be kept; those that
  only make the picture finer than it is shown are not read at all. Blocks are made no larger than needed, down to a single value. If a
  camera has put a small picture inside, and it is large enough, that is taken.
- **BMP and PNG:** each new pixel is the exact mean of the area it covers. PNG needs the last 32 KB it has unpacked. What does not cover all
  is seen on black.
- **`coverdraw.h`, `squeeze.h`:** four rows at a time become blocks of 4 × 4 pixels with two colors and eight steps between them (10 bytes instead of
  32), with a little sharpness added, as making a picture so small takes it away. Drawing mixes them with a pattern, so more shades are
  seen than the display has.

Against the exact mean of all pixels (`sim/pictures.py`) the covers are 30 to 47 dB good, and still 27 dB or more as they are on the
display, with its fewer colors and the round corners.

The cover of a book is made with the same code for JPEG and for blocks, but somewhere else and in another order: see
[Covers of EPUBs](books.md#covers-of-epubs).

## On the display

`grid_tile()` in `shell/tiles.c` draws one folder, `entry()` says where it is:

| So many | The light | Picture | Name |
|---|---|---|---|
| 1 | 100 × 100 at (14, 19): a disc, or with the corners of the cover | cover 96 × 96, 2 pixels inside it, or a sign of 60 pixels | in the middle, y 121, bold; `covers_line` at y 139, where Music has [its bar](ways.md) instead |
| 2, and the last of an odd number | 122 × 67 or 68, across the display; 56 if the bar is below the two | cover 48 × 48, or a sign of 46 pixels, 6 from the left | beside it, 61 pixels wide: `name_beside()` breaks it at spaces, hyphens and underlines, or where a line is full. There is room for four lines, or for three above the bar, and what is left runs in the last one. If a line is free, `covers_line` |
| up to 20 | 60 × 68 | the same, 4 from the top | below it, 60 pixels wide |

More than twenty folders are [a list](ways.md#tiles-or-a-list), and no covers are looked for.

- **`picture()`** draws the cover, or as long as there is none, the sign: at once, so no place is ever empty. It also draws the sign of
  the card.
- **`cover_draw()`** writes nothing outside `g_x0` and `g_x1`. A tile that lies half in the light is drawn twice, each time only on its
  side (`entries()`); whatever is written beyond that wipes out what the first time has drawn above the cover, and the round corners would
  be mixed with the ground twice.
- **`g_large()`** (`gfx.c`) makes a sign as large as it is wanted from the same picture that More uses with 32 pixels: values run evenly
  between its pixels, and then all that is more than glow gets steep edges again. So a sign needs only one picture, whatever its size.
- **`covers_line`** says how much is in each folder in sight; a tile across the display shows it. A folder is read to its end anyway on
  the way to its cover, even to one that is remembered, so that is counted then, and nothing is read for it alone. If the word does not
  fit beside the picture, as with "345 photos", only the number is there. After an error it stays empty.

### The cover of a song

- **`COVER_SONG`** stands for the cover of a single song, the one in `cover_of[]`. `cover_top()` tells which is on show, where, and at
  which size (`cover_at`): in the menu of a song the one that plays, at (3, 1); in a list of up to three songs the chosen one, at
  (16, 55), (40, 90) or (40, 102), 96 × 96 if it is alone and else 48 × 48. Its own picture counts, then a picture file in its folder, but
  never that of another song; or there is the sign. Songs of a playlist have none, as the list does not say where they are without looking
  for them.
- **`song_sign()`** says which: a note, or for a recording the microphone. In the menu of a recording that plays its rate tells what made
  it, as in the list of the Recorder, whatever name somebody gave it: the radio has a sign of its own, Pulse and a part of a song the
  note. A program below the menu has given its memory back (`in_place()`), so the cover of a song is found there, too.
- **A cover in one more list** needs only `cover_top()`: that is asked before each drawing and in each `ticks()`, so it must not read
  anything, and it sets `cover_of[]` and `cover_at`. `scene_list()` draws the picture after the rows, and `ticks()` draws the screen again
  when it has been found. Moving the light in such a list draws the whole screen. While a program is open there is no cover: the parts lie
  in its place, and `cover_blocks` under its variables.
- What a file has inside is found by `song_picture()` in `coverfind.c`: `holds(PLAIN, place, bytes)` is enough for a whole JPEG. That part
  is nearly full. What needs more has to become one of its own. Films have a program for that,
  [with a decoder](videos.md#the-shelf) that brings their pictures straight to the display.
- A larger one has the memory of all four small ones. So nothing small is valid after it (`covers_look()`).

## The file of covers

`A02OS.PIC` on the card, or on the built-in storage once that can be written (`own_file()`). It has one size for ever, 3,178,496 bytes: 64
sectors with notes, then 2,048 pictures of 1,536 bytes; a large cover takes four of them. A folder's key (a sum of its name and place)
says which of the 64 groups it belongs to. In a group the newest comes first and the 33rd pushes out the oldest.

- A picture is written first, then its notes, each with a sum over all it has. Whatever is cut off or damaged, or comes from another card,
  does not add up and is made again. The same goes for all that earlier versions have made, once the number is changed that each sum
  begins with (`cover_check()`).
- As the file never grows, writing covers changes nothing in the tables of the card. Only making it does, in seven pieces of 512 KB, and
  the folder always says how much of it is there. That is done while nothing sounds, and only if 32 MB are free; on FAT32 only if the card
  has noted how much that is, as it would take seconds to count.
- "There is no picture" is remembered, too.
- The folder it lies in may have thousands of files, and looking for it takes its time. That is done on Home, as soon as a card is in
  (`covers_ready()`), so that Music opens at once. A button ends it, and it begins anew half a second after the last button at the
  earliest: the main loop does once more all that is due before it acts on a button, and that would be the whole search.
- What happened to the storage comes first: after an error the file is opened anew, after a failed write nothing is written until a
  storage is started again.

## Beside the music

A step begins only when the song has read as far ahead as it can (`player_fill()`), and it reads on between any two accesses. Two things
may take long in one go:

- FatFs goes through the card's table to a place far behind in a large file. So the song may read on just before each sector of that, too
  (`beside()`, `disk_watch`), and the end of a song is only looked at where a tag may be there (MP3, APE).
- A worn page of the player's own storage takes a tenth of a second. So the song reads on before each page of the system, for a part or
  for the wallpaper (`load_sectors()`).

While a song plays the parts get one turn per piece of sound (26 ms). A song of more than 100 KB a second leaves too little time for
writing (`save_later()`): then covers are only shown, and kept later.

What needs a drawing buffer for itself shares it with the names that run through the chosen tile, and each of these drawings would throw
away what has been read. So names only begin to run when the covers in sight are there, or after four seconds, and each drawing that takes
long leaves twice its time to the covers.

On the song's own screen the next song often has the same cover. So the old one stays until it is known what the next one has.

## Time and memory

Until all four tiles in sight have their covers, the first time, on a usual card at 96 MHz (simulator, with the times measured on the
player):

| Pictures | silent | MP3, 320 kbit/s | FLAC, 24 bits, 96 kHz |
|---|---|---|---|
| 500 × 500, usual JPEG | 1.8 s | 2.1 s | 3.5 s |
| 500 × 500, progressive | 1.8 s | 2.2 s | 3.5 s |
| 1500 × 1500, usual JPEG | 6.3 s | 11.1 s | 18.4 s |
| 1500 × 1500, progressive | 3.6 s | 5.6 s | 7.6 s |

From the file: 30 ms.

| | |
|---|---|
| Always in memory | about 0.6 KB more than with `cover.bmp` alone |
| Each part | up to 9.2 KB, with its variables 9.3 KB; `struct art` and the rest they share 1.2 KB |

## Tests

`sim/art_test.py` (`tools/test.sh art`): pictures of 32 kinds, at all three sizes, against the exact mean of their pixels, songs of 34
kinds, the order, songs of every kind that were broken off, and 1,600 files damaged at random, others with each `SEED`, all in
`sim/art.c`, which has the parts alone. Then the whole system: every kind of folder
on five kinds of storage with a restart; while FLAC and MP3 play, on a slow card, one that stalls, with slow drawing, comparing every
sample; from the same card as the song with clusters from 512 bytes to 128 KB, checked with `fsck`; power lost at every sector written; the
card pulled at every write and at any moment of reading; cards exchanged, changed, full; eight ways in which `A02OS.PIC` can be wrong;
twenty folders, and a list of 3,000; each theme, redrawing in parts (`REDRAW=1`); photos; the song's own screen, also when the next song
begins, and after a program has had the memory of the covers; lists of one to four songs (`short_list`); out of a folder with a large cover
and back, at any moment (`into_one_and_back`); songs that end within their picture (`songs_broken_off`); the photos beside the folders
(`beside_folders`), and that every search comes to an end: 300 files that are no photo, and 20 seconds later no storage is read any more
(`comes_to_an_end`). In `any_keys` any keys are pressed while covers are made, and the card, the cable, a computer, Bluetooth and the
battery come in between; then the player starts with what that has left on the card, and every tile shows its cover. `lines` has names of
every kind beside two folders, `counted` what is said of how much is in them, `rests` looks at a name that runs, `way` goes at random
through one to eight of them in Photos, and in `to_and_fro` the light goes over each tile and back, on both storages: then it has to look
as before, to the pixel.

`sim/art damage ROUNDS SEED` and `sim/art keep ...` are for longer runs: random damage in pictures and songs, and a storage that fails at
random while the file is written.
