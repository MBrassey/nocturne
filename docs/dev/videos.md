# Videos

- [The sound is the clock](#the-sound-is-the-clock) · [The file](#the-file) ·
  [Full screen and the whole film](#full-screen-and-the-whole-film) · [Pictures](#pictures) ·
  [What lies over the picture](#what-lies-over-the-picture) · [Places](#places) · [Below a short list](#below-a-short-list)
- [Trouble](#trouble) · [Time](#time) · [Memory](#memory) · [The converter](#the-converter) · [Tests](#tests)
- What it does: [the manual](../MANUAL.md#watch-videos)

| File | |
|---|---|
| `os/src/videos.c` | keys, menu, sound output, what lies over the picture, where films were left |
| `os/src/avi.h` | the file: chunks, list, jumps, ADPCM. Only `videos.c` includes it |
| `os/src/film_head.h` | what a film says at its beginning, and where films were left: for `videos.c` and `coverfilm.c` |
| `os/src/mjpeg.c`, `mjpeg.h` | the pictures: JPEG, straight into the strips that go to the display |
| `os/src/coverfilm.c` | what stands below a short list, as one of the [parts for covers](covers.md#parts-that-take-turns) |
| `os/src/jpeg_usual.h` | the tables that most films leave out of their pictures |
| `tools/video.py` | the converter |
| `sim/videos_test.py` | the tests |

The decoder for the pictures is a part of its own (`film.bin`). `player_film()` loads it to where the decoders for songs are, since
nothing else plays meanwhile. `WITH_FILM` puts functions of the program beside it that are not needed at every moment (menu, opening,
saving, deleting).

## The sound is the clock

- `pump()` hangs in `feed_also`, so it runs in everything that waits. It decodes the next piece (1,152 samples) as soon as there is room
  in the queue of the output, always from memory, and never waits itself.
- `now()` is the time of the film: the sample that is heard now. It comes from the place where the output reads (`audio_playing()`), and
  between two pieces from the clock. When a film rests in the middle of a piece, it is still right.
- `choose()` takes the picture whose time has come. It is chosen as much earlier as it takes to be half drawn (`early`). That is measured
  with each new picture while the film plays; it rises quickly and falls slowly.
- A picture is left out when the next one is due, too. But if there was time left before one of them within the last half second (`ahead`),
  the film catches up by itself: then one is shown that is up to half of a drawing later than that. If many are to be left out, it goes on
  where the sound is being read, if that is near: so both come with one reading again. Otherwise the list in the file is asked for the
  right one.
- Drawing stops every 12 ms for the keys (`SLICE`), and after each row of blocks for the sound.
- Without sound in the file, silence is played, so there is always a clock. Where the sound of a film pauses or ends early, the film goes
  on in silence, and the program looks for more sound now and then, each time for a moment only (`far`).
- Bluetooth headphones are 180 ms late (`BT_LATE`), and the pictures with them.

In the simulator a picture and the sound that belongs to it are at most 30 ms apart, also on a slow card or if there is no time to draw all
pictures, and at most 50 ms right after a jump.

## The file

AVI is a row of chunks: four letters, a length, the contents. AMV is the same without lengths for the whole and without a list.

- **Pictures and sound** are followed separately, each with a `FIL` of its own, since it is up to the program that made the file how far
  the sound is ahead. The pictures have a window of 18 KB in `codec_mem`. What sound it brings with it is taken from there; everything
  else comes in pieces of 4 KB. As long as there is enough sound for 90 ms, it is not looked for beyond the window.
- **Whole pages:** for any part of a page of 16 KB, however small, the driver of the built-in storage loads all of it, and that takes 6.8
  ms (measured). So each reading for the pictures ends where a page does (`to_page_end()`), and the next one waits until there is room for
  a whole page. A picture may end in the middle of one: `film_more()` reads on while it is drawn. So each page is loaded once.
- **Reading:** `get()` reads whole sectors straight to where they are wanted. FatFs has a command to the storage for each cluster of a
  file; here clusters that lie side by side come with one. With clusters of 4 KB and a slow card that is the difference between 77 and 100
  percent of the pictures.
- **Long files:** when FatFs goes back it has to follow all clusters from the beginning. `seek()` leaves 64 marks on the way, so a jump in
  a film of three hours takes less than a second.
- **Jumps** go by the list at the end of the file (`idx1`), if it is right: from where the film is, forwards or backwards, or by halving.
  In files above 1 GB, as ffmpeg writes them, it covers only the first part. There, and without a list, the pictures are counted from
  where the film is, or from its beginning, if one of these is near. So nothing is guessed after the menu. Everywhere else `leap()`
  guesses from sizes and times, and looks for the next picture. The sound stays with it: sound and pictures keep the distance that they
  have on average at the beginning of the file (`measured()`). As sound comes in blocks, the picture is taken for the next one beside
  which a block begins: most blocks last up to 46 ms, but in some films they last seconds.
- **The first picture** after a jump is drawn before the sound begins, so both come together.
- **Damaged places** are searched for the next chunk that is followed by another (`find()`), 10 to 40 ms at a time, so that the keys, the
  pictures and the sound go on meanwhile.

| What it knows | |
|---|---|
| Pictures | JPEG with 8 bits, not progressive; gray, or colors stored in any usual way (4:4:4, 4:2:2, 4:2:0, 4:1:1); own tables, some of them, or none; restart markers; up to 4,096 × 4,096 |
| Sound | PCM with 8 or 16 bits, IMA ADPCM (`0x11`, and the kind in AMV files); mono or stereo; every rate that the output knows, or that is within 3 percent of one |
| Sizes | files up to 4 GB |

## Full screen and the whole film

A file of [the converter](#the-converter) has two streams of pictures: right behind each picture that fills the display lies the same one
with nothing cut off. The second stream is marked as one that is not shown by itself (bit 0 of the flags in its `strh`). So other programs
show the first one, and the player knows what it has.

Everything that counts pictures goes by the first stream: the list, jumps, places, the time. `to_show()` only decides which picture of a
pair is drawn. So the choice costs reading, but no computing, and the place where a film was left is right for both. If a second picture
is missing, the first one is shown.

## Pictures

`mjpeg.c` never has a whole picture in memory. A row of blocks becomes a strip of `gfx.h`, and that goes to the display in one piece by
DMA.

- **Turning costs nothing.** A block that is put together with rows and columns exchanged is a turned one, and with every second number
  negated a mirrored one. One table does both, and the multiplication, too (`put[]`).
- **Codes** are looked up by 10 bits; that gives the number and how many zeros come before it in one step.
- **Transform:** two columns at a time with the DSP instructions, 16 bits each (the way of Arai, Agui and Nakajima). What is empty is left
  out. For half and a quarter of the size only 4 × 4 or 2 × 2 numbers are transformed.
- **Any other size:** `sample()` calculates the waves right where a pixel of the display lies, at every eighth of a pixel. So 176 × 144 is
  as clear as the display can show it. It takes three times as long.
- **Colors** have 16 bits on the display. Of each four pixels some are a little brighter, so that skies have no bands.
- Plain C does the same on a computer, to the bit; the tests use that.

## What lies over the picture

`make_page()` draws title, time and menu with the usual functions of `ui.h`, in four colors that stand for something else: how much of the
text or of the accent color is to be seen at a pixel. That goes into a mask with 4 bits for each. `lie_over()` mixes it into every strip
on its way to the display. `fade` lets it come and go within a few pictures. So nothing flickers, and the film goes on below.
The sign of **M** stands beside the name whenever that button opens the menu, and the name does not move for it.
If the next picture is long in coming, the last one is drawn once more for that, but only if there is time for it (`idle()`): otherwise
the film would lose one.

For each picture `lie_over()` goes over 75 lines of 160 pixels. Its two loops (`darken()`, `letters()`) take 5 ms for that at 96 MHz. With
30 pictures a second that counts: drawing one takes up to 19 ms and sending it 4, and after 33 ms the next one is due. A new page takes
another 5 ms, five times a second. If there is no time for that, it waits for up to 0.4 s. The simulator counts all that.

Everything can be read whatever the film shows: where there are letters, 13 of 16 parts of the ground's color lie over it, and beyond that
one part less with each line. White letters keep 11 to 1 over a white film. The menu is a list as everywhere, with the light on the chosen
row (`in_light()`): the same colors, round ends and glow as `g_lit()` makes them, worked out for each pixel since these strips may be
turned.

A name that is too long moves by one pixel with each picture, unless there is no time for it. Only the lines at the top are made anew for
that, in 2.6 ms. `to_run` says how far it moves: until its end has been there for a second. After a button the name rests at its beginning
as long as the film plays. In three seconds it would not get far, and what one looks for then is the time.

The mask has room for the lines at the top and at the bottom. The menu needs the whole display, 10 KB, and lies where the sound was: the
film rests then. Held sideways there is no room for five rows in their usual places, so they are 21 lines apart then instead of 23.

## Places

`A02OS.VID` lies [where `own_file()` says](storage.md#what-the-player-remembers), and that of a card if there is one. Two sectors take
turns, each with a sum and a number that rises, so a loss of power leaves one of them whole. In it are 15 films, the latest first: a sum
of name and size, the place in the file, and how many pictures and bytes of sound lie before it. Also which way wide films are held, and
whether films are shown as a whole (`how`).

It is written when a film is left, when it has rested for 0.3 s, so that the display first shows what the button did, and once a minute
while it plays. But as long as buttons are pressed less than a second apart, it waits: a press that comes while a slow card is written to
would be lost. As writing may take 250 ms, so much sound is read ahead first (`brim`). PCM at 44.1 kHz is too large for that: such a film
is only saved when it rests or is left.

## Below a short list

While the list is on show no program is open, so the parts that find [covers](covers.md) do this. `cover_top()` says which film is chosen,
`coverfind.c` opens it, and `coverfilm.c` looks into it:

1. The beginning of the file (`film_open()`, the same as in the program) and, once for a list, `A02OS.VID`: that gives the length and the
   place. Both are drawn at once. That file is looked for entry by entry, since thousands of others may lie beside it.
2. A picture: the first one behind the place where the film was left, or behind a tenth of the file. The way there leads through the table
   of the file system, 512 clusters at a time, and what is there is searched for a chunk that begins like a JPEG, 4 KB at a time and 1 MB
   at most. A black picture, or any with nothing in it, has hardly more bytes than its tables (`PLAIN`). After one of these it is the
   25th that has more, since films come out of the dark slowly. If all are like that, it is the one with the most bytes.
3. What the picture leaves out is put before it (`film_tables()`): the usual tables, and for AMV everything but the data. Then it is a JPEG
   like those in songs, and the other parts go on with it.

- Nothing is read until the choice has rested for 0.3 seconds (`FILM_RESTS`). A button ends it at once, also in the middle of step 1.
- One film has a picture of 96 pixels each way, two one of 72, three one of 48. With four or five there is only room for the words, so it
  ends with step 1.
- A song that plays reads first, before every sector. So it has no gap, however slow the card is.
- Until the picture is there, and if there is none, the sign of Videos is in its place.
- If the storage fails, it is tried again the next time the film is chosen.

## Trouble

| | |
|---|---|
| A read fails | the file is opened again, and the film goes on where it was. The fifth time in a row: "Can't read it", and the list |
| Card pulled out | the system closes the program, and shows the list |
| Card exchanged so quickly that nobody noticed | a file of this name with another size is not this film: the list is shown. No place is looked for behind the end of a file, as FatFs stays there without an error |
| The place cannot be written | that is not tried again; places are kept in memory |
| A damaged picture | what follows it stays as it was; the next one is whole again |
| Wrong lengths, sizes, rates | limited, or taken from what has been seen of the file |
| No picture of a known kind | "Can't play this". At the end of a film such files are passed over |

## Time

Counted in the emulator with the finished ARM code, not measured on a player. Two cycles for each instruction are what songs take on a
real one. Sending a whole picture takes 3.7 ms more (measured).

| Pictures in the file | One takes, at 96 MHz | In a second, at most |
|---|---|---|
| 160 × 104 | 12 ms | 60 |
| 160 × 128 (from the converter) | 14 ms | 49 |
| 176 × 144 | 41 ms | 25 |
| 320 × 240, 4:2:0 | 24 ms | 30 |
| 320 × 240, 4:2:2 | 27 ms | 28 |
| 640 × 480, 4:2:2 | 91 ms | 9 |

Films of the converter have 24 to 30 pictures a second, so they take half to two thirds of the time at 96 MHz. If a film needs more than
0.7, [the processor runs at 144 MHz](../DEVELOPING.md#the-speed-of-the-processor) a quarter of a second later, and all this takes two
thirds as long. The last column is from the simulator with that, large pictures (10 KB for 160 × 128), the sound, and 1 ms for each
command to the storage. The two tables below are for 96 MHz.

| The card takes for a command | 1 ms | 4 ms | 6 ms | 9 ms | 12 ms |
|---|---|---|---|---|---|
| A camera's film: 25 pictures a second of 10 KB, PCM | 100 % | 100 % | 76 % | 32 % | 19 % |
| From the converter, one stream of pictures, 30 a second | 100 % | 100 % | 100 % | 100 % | 100 % |
| Both streams, 24 a second | 100 % | 100 % | 100 % | 100 % | 89 % |
| Both streams, 30 a second | 100 % | 100 % | 100 % | 93 % | 12 % |

Those are the pictures that are shown, with clusters of 4 KB. The sound had no gap in any of them.

From the built-in storage, with 6.8 ms for each page that a reading touches:

| Films of the converter, both streams | Pages for a picture | Shown | Left of the time for each picture |
|---|---|---|---|
| 24 pictures a second | 0.8 | 100 % | 18 of 42 ms |
| 30 a second | 0.9 | 100 % | 9 of 33 ms |

If a reading took what there is room for, wherever that ends, it would be 3.1 pages for each picture, and only 73 percent of the pictures
of the first film would be shown.

**Measured on a real player:** *Big Buck Bunny*, 24 pictures a second and stereo sound, was shown with 23.9 to 24.1 pictures a second,
both filling the display and whole. One with 30, filling the display, was looked at from its very first picture on, with name and times
over it, read from the built-in storage: none of 126 pictures was left out in any of five rounds, nor any of 75 after a volume button.
The longest time from one to the next was 44 to 50 ms. There was no gap in the sound.

## Memory

| | Bytes | Room |
|---|---|---|
| The program | 10,596 | 10,752 |
| Its variables: 8 KB of sound that waits to be decoded, 3.5 KB for the mask | 13,064 | 14,000 |
| The decoder, its tables, and what `WITH_FILM` puts there | 20,312 | 20,464 |
| `coverfilm.c`, where the wallpaper lies: code, variables | 3,932 + 516 | 9,576 |
| Always there: code and signs; 116 of it for what is below a short list | 459 | |
| Always there: variables (`places`, in `EXTRA`) | 252 | |

- **Lent by the player:** `codec_mem` (the window), `shared_buf` and `more_buf` (five pieces of sound, 4 KB of the file), `song_in` (8 KB
  more of sound), `song_wide` and `codec_more` (tables of codes).
- **Stack:** at most 1,120 bytes of its own, below `tick()` when the next film is opened.

## The converter

`tools/video.py` needs Python 3.8 and `ffmpeg`. [`nocturne add`](send.md) uses its functions. By itself it only makes the files:
`video.py FILM... -o FOLDER`.

| | |
|---|---|
| `look(path, sound)` | what is in the file, and which sound is meant |
| `room(film)`, `parts(film, sizes)` | about how many bytes the new file has, and how many files there will be |
| `make(film, folder, progress, how, mark)` | makes them, and returns them with what the person should know. `progress(done)` is called with 0 to 1 |
| `ready(path)` | how many seconds of film the player shows of this file as it is. 0: something is not as it should be, or missing |
| `convert(path, folder, ...)` | all of it. They raise `Problem`, with a sentence for the reader |

Two `ffmpeg` do the work, joined by a pipe. The first brings pictures and sound into one form. When the size of the pictures or the number
of channels changes in the middle, as on television, `ffmpeg` begins anew with all its filters. That does no harm here. What must not
begin anew is in the second: the rate, the loudness, and the time that both have in common.

The second writes into a pipe, too. `put_together()` makes the file from that: a list of everything, also above 1 GB, sound in pieces of 2
KB, 0.2 seconds ahead of its pictures, and the two pictures of a moment side by side.

Films are foreign files. Formats that name other files, scripts or addresses are never opened (`NEVER`), each `ffmpeg` has a limit for its
memory, and one that has not got on for ten minutes is ended.


- **Size:** pictures get the size that they have on the display, and are never scaled there. `shapes()` decides: the first one fills the
  display, cut in the middle. That suits subtitles that are a part of the picture, too, since they are in the middle themselves. The
  second one is made if more than a twelfth of the picture has to go for the first; it adds 60 to 80 percent. `--whole` makes only that
  one.
- **Put right on the way:** videos that a phone has filmed sideways, black bars that are part of the picture (`without_bars()`, so they
  are in neither of the two), the stripes of old television (interlaced), HDR, uneven rates. Small pictures are sharpened a little.
- **Sound:** ADPCM at 44.1 kHz, all films equally loud (−14 LUFS).
- **One file** has 4 GB at most: about three hours with both pictures, or six with one. If a file gets too large for that, or for the room
  there is, it is made again without the second pictures (`Full`). What is still too long goes on in another file.

Quality 3 was chosen by this, with 48 pictures of 160 × 128 as the player shows them:

| Pictures | Bytes | Against the original |
|---|---|---|
| 4:2:0, quality 2 | 6,734 | 35.7 dB |
| **4:2:0, quality 3** | 5,328 | 34.7 dB |
| 4:2:0, quality 4 | 4,482 | 33.9 dB |
| 4:2:2, quality 3 | 6,136 | 36.3 dB |

With 30 pictures a second and sound it makes 200 KB a second: a tenth of what a slow storage reads. More than 30 would leave little time
in reserve, and sizes above 160 × 128 cost time and gain nothing.

The same by hand, for a wide film:

```sh
ffmpeg -i film.mp4 -vf "fps=25,crop=min(iw\,ih*5/4):ih,scale=160:128:flags=lanczos,format=yuvj420p" \
  -c:v mjpeg -q:v 3 -huffman default -c:a adpcm_ima_wav -ar 44100 -ac 2 film.avi
```

`-huffman default` saves the player the work of making tables for every picture.

## Tests

`tools/test.sh videos`, or `sim/videos_test.py [part of a name]` (`SEED=N`, `JOBS=N`). Without `ffmpeg` it says so and does nothing. All
films are made anew.

| | |
|---|---|
| `exact` | ten films of all kinds, one with restart markers in each picture. Each picture on the display against the one that `ffmpeg` decodes and scales; the sound sample by sample |
| `together` | each picture has its number in it and each sample its time: how far apart are they, and how many pictures were left out? Five minutes; slow cards, drawing, decoding |
| `apart` | sound that comes by the second, pauses, is empty or ends early, and pictures that do |
| `jumps` | short and held, with a list, without one, with half of one, and in a file of 4 GB |
| `goes on`, `the other way round`, `delete` | what is remembered, with a card, without one, and if nothing can be written |
| `in time again` | the first pictures after the menu, a pause, a jump and a turn |
| `in time after the menu, no list` | the film goes on with the same picture, though its sizes would mislead a guess |
| `in time while something comes and goes` | no picture is left out, or late, for the name, the times and the volume |
| `in time with 30 pictures a second ...` | the same while all that is on show without end, over pictures as large as those of films, and while a long name runs; also if the player never goes beyond 96 MHz |
| `in a list of` | one to six films: what is said below the list, whether the film really goes on there, and whether the picture is from that place |
| `small pictures` | eleven kinds of films: the picture is one of the film's, from behind its first tenth, in the right colors and the right way up |
| `it is dark there` | films that are black where the small picture would be from: it is the first one after that in which it is light. A film that stays black has a black one, and within 3 seconds |
| `in a folder, and back` | the tiles of folders keep their own words |
| `keys while it is looked for` | each button is answered within 70 ms (130 with a slow card) while a song plays, also with a film of 4 GB, one whose beginning never ends, and 1,000 files with long names beside the folders |
| `damaged below a list`, `trouble below a list` | 720 damaged films, three in each folder; cards pulled out, exchanged or failing |
| `a long name`, `a very long name`, `a name that fits` | how long all that stays when the film begins; the name moves by one pixel at a time, and not at all after a button |
| `the sign between the times` | bars while the film plays, an arrow while it rests, also after a jump, and at once |
| `first the display, then the card` | menu and sign are there within 250 ms, however long the card takes for saving, and the place is saved while the film rests; no press is lost meanwhile |
| `both kinds`, `the whole film` | films with two kinds of pictures: exact, in time, after jumps, on a slow card, from the built-in storage with the time that a page takes, with and without sound; a place that was left in one way and is gone on from in the other |
| `full screen or whole`, `five rows` | the choice counts for all films, and after switching off; only films that have one get the row; all five rows are in sight, held in either way |
| `the chosen row` | in each style, over films of four colors: is its light the one of the list, line by line, with the same glow around it? |
| `the way to the menu` | the sign of **M** at the upper right whenever that opens the menu, and the name stays in its place then |
| `can be read` | name and times over a white and a black film, held in all three ways: at least 7 to 1 between letters and ground |
| `films of phones` | are listed, and say what to do with them |
| with `card`, `no card` | headphones, speaker, Bluetooth in all ways, power menu, alarm, sleep timer, dark screen, locked buttons |
| `any keys` | with films deleted, headphones pulled out and the battery empty |
| `trouble` | cards pulled out, exchanged, slow or failing at any moment |
| `the card is out, and somebody has noticed it` | with a film that cannot be played on show, or a photo: the next film, or a song that is on the card, is asked for before the system looks whether the card is still there |
| `another film of that name` | the card exchanged unnoticed at any moment, also while the place is being saved, for one on which the film has another length, no, one or two pictures, a list that ends early, or nothing in it |
| `damaged`, `garbage in between`, `codes missing` | 2,400 films with wrong bytes, pieces missing or doubled, others with each `SEED`, and lengths that lie; undamaged pictures between damaged places have to be right |
| `converted` | what `video.py` makes of 16 kinds of videos: both sizes, rate, colors, loudness, sound in time, what other programs show; files that get too large; odd names; 13 kinds of wrong files; Ctrl+C |

`WORK=200` makes drawing twice as slow, `SECTOR=4000` a card that needs 4 ms for a command, `NAND=` the same for the player's own storage,
and `NANDPAGE=6800` for each of its pages that is touched. `BLITLOG=file` writes down everything that is sent to the display, with the
sample that is heard at that moment.
