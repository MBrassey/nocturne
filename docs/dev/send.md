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
| `tools/levels.py` | which of a computer's folders the player gets, too: not those that a system has made itself |
| `tools/stock.py` | what was converted, and stays on this computer for the next player |
| `tools/places.py` | where to: finds the player's drives, a card or a folder, mounts and unmounts |
| `tools/storage.py` | a storage as the computer sees it. Files get there whole or not at all |
| `tools/findmusic.py` | the lists for Find music, on a card with [more than 2,000 songs](library.md#on-a-computer): also `nocturne lists` |
| `tools/video.py`, `tools/song.py`, `tools/photo.py`, `tools/book.py` | make the files. Each also works by itself: `photo.py FILE... -o FOLDER` |

They need Python 3.8, its library, `ffmpeg`, and nothing else. Nothing is sent anywhere. Foreign files are not trusted: `ffmpeg`,
`ffprobe`, `pdftotext` and the converter of books are programs of their own, are started without a shell, and have limits for time and
memory. Formats that lead `ffmpeg` to other files, to the network or to a script are never opened (`NEVER` in `video.py`).

## From end to end

1. `found()` lists all files that are meant, and which folder each belongs to. A link that leads back into a folder ends there. Hidden
   names stay out (`NOT_MEANT`), and so do the folders that a system and its programs have for themselves, such as `Program Files`
   (`SYSTEM`), and those that a phone does not show (`.nomedia`). `levels.named()` then takes those away from the top of the others that
   nobody has named, such as `Documents and Settings`, the user, `My Music` and `iTunes Music`, in the languages of the player, down to the
   first one that is none of these. The folder that the person wants to have keeps its name, unless it is one of these itself. Further down
   they are left out if one of them has a name that only a system gives, such as `Users` or `iTunes Media`, as where somebody keeps all of
   an older computer. `Kids/Videos/Music` stays there. Only names count, so a song gets to the same place again.
2. `looked_at()` makes a `Thing` of each file, several at a time: `Film`, `Song`, `Photo`, `Book`. `chosen()` decides what only lies
   beside something and makes covers of pictures. What goes into another file, as subtitles do, is in its `beside`: nobody is told that
   such a file is nothing for the player. Of things that are the same and go into the same folder `without_twins()` leaves one, for two
   users of a computer may have had the same album.
3. `places.player()` opens the drives. A `There` for each knows what is in the folders that matter.
4. `put()` asks each thing whether it is there already, on any of the drives. For the rest it takes the first drive that has room for
   everything, or else the one with the most room, and leaves out what does not fit.
5. `Work` converts and copies at the same time. A film counts as four things, and at most sixteen are converted at once, or as many as
   there are processors. One is copied at a time, and at most seven things wait for that, or more if they are small.
6. `the_end()` says what became of everything. `Result` has collected that on the way: a line for each kind, and below it why something is
   not there. If all is of one kind and has arrived, one sentence is enough. The last line says what to do with the player now.

Thousands of files are nothing special. Each file on the player is looked into once at most (`There.group()`), folders are listed once,
and more than three files of a kind in a folder get one line together.

**For the next player.** What was converted stays in `~/.cache/nocturne/add` (on macOS in `~/Library/Caches`), each thing in a folder that
is named after its key, the folders it goes into, and the version of Nocturne: another one may convert better. Whoever wants the same
again gets it from there, after its sum was compared. At most 20 GB stay, and never more than a quarter of what would be free on the disk.
What nobody has wanted for the longest time goes first, and after a month in any case; `nocturne clean` deletes all of it (`stock.py`).
Two commands at once would get in each other's way there, so the second one says so and ends.

## What a file is

`things.seen()` looks at the first 4 KB. Pictures and packed books are known by their beginning, songs that the player can play by
`song.at_sight()`, which reads as much of them as the player does. The rest is a question for `ffprobe`. The name only decides where the
contents do not: `.mka` is a song even if there is a picture in it, and `.txt` in a folder is a book. For a file in a folder that is
nothing for the player a reason is only given if it claims to be something (`MEANT`), and always for one that the person has named. The
table at the end counts the others.

## There already?

What is copied as it is, is known by its length and three places in it, 17 in large files. What is converted has a **key**: 16 bytes made
of the same of the original file, and of what is to be made of it. It is written into the new file, where the player does not mind it:

| | |
|---|---|
| film | an unknown piece `NOCT` in the head of the AVI file, with the number of the part and whether it is the last. A film is found anywhere in `Videos`, whatever it is called by now. Its [subtitles](videos.md#the-converter) count, too: with others it is another film |
| song | the tag `NOCTURNE`; in M4A the last 28 bytes, a piece called `free` |
| photo | `ImageUniqueID` in the EXIF data; in a GIF a comment |
| cover | none: there is one in a folder, and one that somebody else has put there stays |
| book | none, as a text has no place for it. `~/.cache/nocturne/add/books2` notes what became of which file. Without that it is converted, and then compared. A text that is there without its cover gets that |

Songs, photos and books are looked for in their folder, songs without a folder everywhere in `Music`. If there is no such folder, but
another one of the same name has most of what goes into it, somebody has moved it, or an earlier version had another place for it. Then
`There.follow()` takes that one, also for what is new in this storage. It goes by the names and lengths that are listed already, and reads
only where these fit. A playlist says where its songs are, so the same one may lie anywhere.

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
for panoramas, but never more than 1600), in front of it the day (`DateTimeOriginal`) and a small picture of 160 x 120 for the grid. If the
photo does not know its day, its name may have it (`IMG_20240624_101112`). Otherwise it stays unknown, and the player shows the name: the
date of the file would only say when it was copied or downloaded. It is kept as it was. What is transparent lies on white.

## Books and playlists

`tools/book.py` runs as a process for each book. It makes a text and, if the book has one, its cover ([the shelf](books.md#the-shelf)). That is
what the book itself calls so (`cover_of()`): EPUB in three ways, from the newest to the oldest, and then a page with nothing but a picture
before the first text, or a picture called "cover"; FB2 in its description; a PDF has its first page, if that has few words and is not white.
`tools/cover.py` lets ffmpeg make it 128 pixels wide. A cover that is damaged, or missing, is no reason to leave out the book. A playlist is read as every player writes them, also with paths of Windows or with
`file://`. Of a path that does not exist here, the end is enough. It is written anew as `.m3u8`, with the paths that the songs have on the
player from `Music` on, after everything else is there.

## Whole or not at all

`Storage.put()` writes to `.nocturne-KEY.part`, which the player does not show. After every 8 MB everything is sent to the storage. At the
end the file is read back past the memory of the computer (`O_DIRECT`), compared, and only then renamed. If something is wrong, it is
written again from there on, up to three times; then the storage is worn out, and it says so. If it was broken off, the next command
compares what is there and goes on behind it. The name is sent to the storage as well, together with the length, which FAT keeps beside
it.

A name that is taken gets a number, also if it differs only in capital letters. Names are made so that FAT, exFAT, Windows and the player
can have them: 110 bytes for a file, ten folders and 150 bytes for all of them. What is too long loses its middle, as `CD 1` at the end may
be all that tells it from the next one; and of more than ten folders the first one stays and the last nine, among them the artist and the
album.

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
| `subtitles` | a file beside a film, others in it, single sentences in another language, chosen by number and by language, none at all, letters of an old code page, an `ffmpeg` that cannot draw any: what is in the picture at each half second, above or below, and what is said about it |
| `every kind of song` | 27 kinds, each with a tone of its own: the folder is played from its first song to the end of its last one, and each tone is heard for as long as it should be. Titles and covers are there |
| `every kind of photo` | a picture with a color in each corner, in all eight ways that a camera can be held, and in every format this computer can write: is it upright on the display, how large is it, is the small picture right, and the day? |
| `every kind of book` | each is opened in the simulator, and its third chapter |
| `folders`, `what belongs together` | names of every kind; covers, lyrics, scans, posters, the same file twice; what the player finds of a playlist |
| `an old computer` | one folder with songs, photos, a film, books, programs, an archive, hidden files and the folders of Windows: where each of them gets, and every line of the table at the end, also the second time |
| `what other systems make` | an XP with two users, a Windows 11, a Mac, a stick, folders in other languages: an album is where somebody would look for it, and what both users had is there once |
| `moved on the player` | an album and photos that somebody has moved there: nothing is added again, and new songs go to the others. Another album whose folder has the same name stays apart |
| `the next player` | ten players in a row with the same files: what is converted, and what stays, also if something there is damaged, too old, too much, or from another version |
| `thousands of files`, `names with numbers` | 4000 songs of the same length; eighty photos `Holiday (1)` to `Holiday (80)`, each looked into once at most |
| `lists for Find music` | made by `nocturne lists`, and by `nocturne add` when songs came onto a card; not for a few songs, nor in a folder that is no card. `large_test.py` compares them with those of the player |
| `ended at any moment`, `ended while it looks` | Ctrl+C, the end of the session, and `kill -9`, up to 14 times in a row: nothing half ever has a name, and nothing is converted twice |
| `to the player`, `storage or card`, `waiting` | the 24 ways to a drive: original system, Nocturne, card, mounted or not, in use, locked, read only, none; which of the two is taken; a player that comes later |
| `storage: ...` | broken off before every single thing that is done to a storage, full and gone at every one, bits that change, names |
| `reasons`, `options`, `where to`, `not enough room`, `unplugged`, `in a window` | what the names say |
| `what is ready` | 400 spoilt films: none passes that is not whole |
