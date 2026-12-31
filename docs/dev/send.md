# Onto the player: `nocturne add`

- [Files](#files) · [From end to end](#from-end-to-end) · [What a file is](#what-a-file-is) · [There already?](#there-already) ·
  [Songs](#songs) · [Photos](#photos) · [Books and playlists](#books-and-playlists)
- [Whole or not at all](#whole-or-not-at-all) · [The player's drives](#the-players-drives) · [Tests](#tests)
- What it does: [the manual](../MANUAL.md#one-command-for-everything)

## Files

| | |
|---|---|
| `tools/send.py` | the command: what is meant, what is there already, what fits; the work, and what is said about it |
| `tools/things.py` | films, songs, photos, covers and books: what a file is, where it goes, how it is known again; playlists |
| `tools/places.py` | where to: finds the player's drives, a card or a folder, mounts and unmounts |
| `tools/storage.py` | a storage as the computer sees it. Files get there whole or not at all |
| `tools/video.py`, `tools/song.py`, `tools/photo.py`, `tools/book.py` | make the files. Each also works by itself: `photo.py FILE... -o FOLDER` |

They need Python 3.8, its library, `ffmpeg`, and nothing else. Nothing is sent anywhere. Foreign files are not trusted: `ffmpeg`,
`ffprobe`, `pdftotext` and the converter of books are programs of their own, are started without a shell, and have limits for time and
memory. Formats that lead `ffmpeg` to other files, to the network or to a script are never opened (`NEVER` in `video.py`).

## From end to end

1. `found()` lists all files that are meant, and which folder each belongs to. A link that leads back into a folder ends there.
2. `looked_at()` makes a `Thing` of each file, several at a time: `Film`, `Song`, `Photo`, `Book`. `chosen()` decides what only lies
   beside something and makes covers of pictures.
3. `places.player()` opens the drives. A `There` for each knows what is in the folders that matter.
4. `put()` asks each thing whether it is there already, on any of the drives. For the rest it takes the first drive that has room for
   everything, or else the one with the most room, and leaves out what does not fit.
5. `Work` converts and copies at the same time. A film counts as four things, and at most sixteen are converted at once, or as many as
   there are processors. One is copied at a time. What is finished waits in `~/.cache/nocturne/add` (on macOS in `~/Library/Caches`), at
   most seven things, or more if they are small. It goes when it has arrived; what nobody has come for in a week goes, too. Two commands
   at once would get in each other's way, so the second one says so and ends.

Thousands of files are nothing special. Each file on the player is looked into once at most (`There.group()`), folders are listed once,
and from three files of a kind in a folder on there is one line for all of them.

## What a file is

`things.seen()` looks at the first 4 KB. Pictures and packed books are known by their beginning, songs that the player can play by
`song.at_sight()`, which reads as much of them as the player does. The rest is a question for `ffprobe`. The name only decides where the
contents do not: `.mka` is a song even if there is a picture in it, and `.txt` in a folder is a book. A file in a folder that is nothing
for the player is only named if it claims to be something (`MEANT`); one that the person has named always is.

## There already?

What is copied as it is, is known by its length and three places in it, 17 in large files. What is converted has a **key**: 16 bytes made
of the same of the original file, and of what is to be made of it. It is written into the new file, where the player does not mind it:

| | |
|---|---|
| film | an unknown piece `NOCT` in the head of the AVI file, with the number of the part and whether it is the last. A film is found anywhere in `Videos`, whatever it is called by now |
| song | the tag `NOCTURNE`; in M4A the last 28 bytes, a piece called `free` |
| photo | `ImageUniqueID` in the EXIF data; in a GIF a comment |
| cover | none: there is one in a folder, and one that somebody else has put there stays |
| book | none, as a text has no place for it. `~/.cache/nocturne/add/books` notes what became of which file. Without that it is converted, and then compared |

Songs, photos and books are looked for in their folder, songs without a folder everywhere in `Music`.

## Songs

`song.at_sight()` has the conditions of the player ([Songs](decoders.md)): FLAC with blocks up to 9216 samples, 24 bits and two channels,
AAC-LC, WMA 1 and 2, no more than 96 kHz, and so on. What does not fulfill them:

- MP3, AAC-LC and Vorbis in another wrapping are only repacked, bit by bit the same;
- what has lost nothing becomes FLAC: 24 bits if there were more than 16, at most 48 kHz, two channels;
- the rest becomes MP3 with a variable rate of the best kind (`-q:a 0`).

Tags stay, and so does a picture in the file, as a JPEG of at most 500 pixels.

## Photos

`photo.look()` reads JPEG, HEIC and AVIF by itself: size, orientation, day, and the tiles that phones cut a picture into. `ffmpeg` gets
the tiles as a stream and puts them together. Raw files are not developed: the camera has put a JPEG into them, and the largest one is
taken. `photo.make()` writes a baseline JPEG, 4:2:0, quality about 88, with 640 pixels on the long side (256 on the short one at least,
for panoramas, but never more than 1600), in front of it the day (`DateTimeOriginal`) and a small picture of 160 x 120 for the grid. The
date of the file is that of the original. What is transparent lies on white.

## Books and playlists

`tools/book.py` runs as a process for each book. A playlist is read as every player writes them, also with paths of Windows or with
`file://`. Of a path that does not exist here, the end is enough. It is written anew as `.m3u8`, with the paths that the songs have on the
player from `Music` on, after everything else is there.

## Whole or not at all

`Storage.put()` writes to `.nocturne-KEY.part`, which the player does not show. After every 8 MB everything is sent to the storage. At the
end the file is read back past the memory of the computer (`O_DIRECT`), compared, and only then renamed. If something is wrong, it is
written again from there on, up to three times; then the storage is worn out, and it says so. If it was broken off, the next command
compares what is there and goes on behind it. The name is sent to the storage as well, together with the length, which FAT keeps beside
it.

A name that is taken gets a number, also if it differs only in capital letters. Names are made so that FAT, exFAT, Windows and the player
can have them: 110 bytes for a file, eight folders and 150 bytes for all of them.

## The player's drives

`places.player()` takes the first of these that is there:

1. the drives of the original system: USB `10d6:1101` with a version below 9.00, found in the device tree. The first is the built-in
   storage, the second the card. On macOS a drive that is called `AGP-A02T`;
2. those of a Nocturne that runs, if they can be written: `usb.drives()`
   ([how a program asks for them](drives.md#for-programs-on-the-computer));
3. a mounted FAT or exFAT drive with files of a Nocturne on it, such as `A02OS.CFG`.

What is not mounted is mounted with `udisksctl`, which needs no password. It is unmounted on every way out, and Ctrl+C does not disturb
that. If one of the two drives cannot be opened, the other one is used.

## Tests

`tools/test.sh send`, or `tools/test_send.py [part of a name]` (`JOBS=N`, `SEED=N`). The computer in it is a stand-in: device tree, list
of mounts and `udisksctl`. No test looks for a real player or drive.

| | |
|---|---|
| `every kind of film`, `a film in parts` | twenty kinds of films, each with a color and a tone of its own, are made, added, and played by the simulator, with a card and without one: does each picture have its color, move, and sound right, to the end? Added again, nothing is done |
| `every kind of song` | 27 kinds, each with a tone of its own: the folder is played from its first song to the end of its last one, and each tone is heard for as long as it should be. Titles and covers are there |
| `every kind of photo` | a picture with a color in each corner, in all eight ways that a camera can be held, and in every format this computer can write: is it upright on the display, how large is it, is the small picture right, and the day? |
| `every kind of book` | each is opened in the simulator, and its third chapter |
| `folders`, `what belongs together` | names of every kind; covers, lyrics, scans, posters, the same file twice; what the player finds of a playlist |
| `thousands of files`, `names with numbers` | 4000 songs of the same length; eighty photos `Holiday (1)` to `Holiday (80)`, each looked into once at most |
| `ended at any moment`, `ended while it looks` | Ctrl+C, the end of the session, and `kill -9`, up to 14 times in a row: nothing half ever has a name, and nothing is converted twice |
| `to the player`, `storage or card`, `waiting` | the 20 ways to a drive: original system, Nocturne, card, mounted or not, in use, locked, read only, none; which of the two is taken; a player that comes later |
| `storage: ...` | broken off before every single thing that is done to a storage, full and gone at every one, bits that change, names |
| `reasons`, `options`, `where to`, `not enough room`, `unplugged`, `in a window` | what the names say |
| `what is ready` | 400 spoilt films: none passes that is not whole |
