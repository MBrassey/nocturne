# Songs: from the file to the sound

- [The way of a song](#the-way-of-a-song) · [One song after the other](#one-song-after-the-other) · [The decoders](#the-decoders) ·
  [A new kind of file](#a-new-kind-of-file) · [Memory](#memory) · [Speed](#speed)
- [MP3, MP2 and MP1](#mp3-mp2-and-mp1) · [FLAC](#flac) · [AAC and MPEG-4](#aac-and-mpeg-4) · [WAV](#wav) · [Titles](#titles) ·
  [Tests](#tests)
- With pages of their own: [Ogg Vorbis](ogg.md) · [Windows Media Audio](wma.md) · [Monkey's Audio](ape.md)

## The way of a song

`player.c` reads the file and sees to everything around it; a decoder only turns bytes into samples.

1. **Which kind it is.** `kind_of()` goes by the end of the name, `kind_inside()` by the first bytes behind the tags. Where they disagree,
   the bytes are right: many files have a wrong ending.
2. **The decoder.** `decoder()` reads it from the firmware image if another one is in memory
   ([why](../DEVELOPING.md#parts-read-when-needed)). Its `open()` finds title, length, and where the sound begins and ends.
3. **Reading.** `fill_in()` keeps `song_in` (8 KB) full, in whole sectors to an aligned address: that is one command for the card.
4. **Decoding.** `frame()` makes up to 1152 samples, `tone()` ([equalizer](sound.md)) changes them, `audio_queue()` takes them. Six
   buffers go round. Up to four pieces wait for the DMA, about 100 ms. At another [speed](tempo.md) `tempo.c` stands between the first two,
   and takes one or two of the buffers.
5. **Going on during any other work.** `player_pump()`, run by every `wdt_feed()`, decodes what is in memory already. `player_fill()`
   reads on as well; it is called where no picture is being sent and no file is being used.

| What else can happen | |
|---|---|
| More than 64 kHz | the decoder halves the rate (`halve.h`), so that the queue lasts as long as with other songs, and Bluetooth gets a rate it knows. `song.hz` is the rate that comes out, `FILE_HZ` that of the file |
| Damage | what is damaged is left out. In MP3, MP2, AAC and WMA the sound glides over the gap |
| A read fails | `reopen()` opens the file again and goes on at the same place, three times at most at each. If nobody can read that place, what waits is heard to its end, and `past_hole()` goes on a second later. If that is no better, two, four, eight seconds later. If the song is over by then, it ends at that place, and the next one follows. Many decoders look at the end of the file before they begin, for tags or for the length. If nobody can read that, the file ends before it (`opened()`) |
| The card loses its contact | the driver asks it again for 0.15 s. After that whoever needs it waits until it is back, up to 0.6 s, and asks once more (`card_back()` and `store_again()` in `library.c`): a folder that cannot be read says nothing about the next song. `card_tick()`, which only looks now and then whether one went in or out, waits if the song that pauses is on the card, and not while one from the player itself is heard. A card that is away for longer has been pulled out |
| The decoder cannot be read | the player says "Can't open: try again" and stops, and the song keeps its place. Only when others have been heard before it, the music goes on with the next one |
| Nothing but rubbish | after 2 MB without a sample the player gives up. Until then all buttons work |
| Winding | `player_seek()` collects steps of 5 seconds, `find()` says where in the file that is |
| The rate changes in the middle | the queue plays to its end, then the output starts with the new one: such files are several songs joined |
| Another song | it joins the last one, if it has the same rate |

[**The picture of the music**](visualizer.md) gets the piece that is heard at that moment (`audio_playing()`), not the one that was just
decoded. `bands()` measures 24 pitches from 55 Hz to 14.5 kHz with Goertzel's filters; `viz.c` draws them, and the wave itself.

## One song after the other

When a song is over, its last pieces still wait: 70 ms or more. In that time `goes_on()` finds the next one, and `play_file()` opens it. If
that has the same rate, its first piece joins the queue as if it belonged to the same song: nothing is stopped or set up again, and the
equalizer, `tempo.c` and the filters of `halve.h` go on with what they had. `cur_hz` is the rate of the sound that waits, 0 if there is none.
`player_rest()` plays all that waits to its end. That happens before a song with another rate, before one that cannot be played, and when
none follows.

A button that is pressed in the last fifth of a second waits until the next song is there (`nearly_over()`): what it leads to may take 80 ms
to draw. What was pressed before that is drawn, and then the next song is opened: so that both are done in time, the processor runs at 144 MHz
in the last second of a song, which needs no more energy than 96 do. In the last three seconds nobody looks whether a card went in or out either
(`card_tick()`): one that does not answer is asked for 150 ms, or for up to 600 if a song of it is paused. Nor in the half second after a
button, or for up to five seconds while one is held: what it has set in motion on the display would stand still halfway.

The settings, with the place in the song, are written ten seconds after its beginning. A song that needs more than 100 KB a second leaves no
time for that (`save_later()`), and a shorter one is over by then. For these it is done as soon as all of the file has been read (`np_read()`):
what is left of the song, about a tenth of a second, is in memory, and `player_pump()` goes on with it meanwhile. That is enough for a card that
takes 16 ms for each sector it writes. If the power goes soon after that, the music goes on with the end of this song.

If the card makes a pause at that moment, or a program has much to do, the next song may come too late. `player_pump()` sees that when the
last piece has begun: it adds what was still held, and silence, into which the sound falls (`over`). The next song comes behind this
silence, and begins as the first one does: with two pieces at once, so that it does not stop again. Its page is drawn then. Silence comes once at
most, and nothing may come between two samples of a song. So it is too late for it when the first ones wait already (`held`); and what a decoder
has begun, but not finished, moves behind the silence, where it goes on collecting (`begun`).

- **Short pieces wait for more.** The last piece of a song may be a single sample. What lasts less than 20 ms may be over before the next
  piece is in the registers of the DMA, and would be heard twice. So it stays in its buffer (`held`), and the next samples come right behind it.
- **Silence that belongs to no song.** An encoder works in whole frames, and its filters are late. So it adds some samples in front and behind,
  50 to 100 ms together. How many is in the file: in MP3 in the tag that LAME and others write into the first frame, and 529 samples of the
  decoder itself come on top (`added()` in `mp3.c`); in MPEG-4 in an edit list or in iTunes' own text `iTunSMPB` (`where_it_is()` in
  `m4a.c`); in Ogg Vorbis in the number of samples that each page has. Without them, or if they cannot be true, nothing is left out.
- **No click.** Songs that were recorded in one piece fit together to the sample. Others may not: one ends in the middle of a loud note, and the
  next one begins with silence. If the step between them is far larger than those that follow, `join()` lets the new song begin where
  the last one has ended, and come to itself within a few milliseconds. Silence comes behind a song in the same way, and is always as
  long: `DIE_AWAY` samples, 22 ms at 44.1 kHz. They go to the output with the song, so whoever counts samples in a test has to know of them:
  `sim/edges.py` does, and `sim/fuzz.c` proves that they are right and leaves them out. Where they take two pieces, the second has
  `LEAST_LAST` samples at least: nothing may follow it.
- **What is seen changes when it is heard.** `show()` draws the page of a song as soon as its first piece waits, 40 to 75 ms before it is
  heard. So the name is there at that moment, and not before. If that piece holds only the end of the one before, the page waits for the next
  piece: `player_pump()` can go on with a song, but not begin one. Next in the first third of a second of a song was meant for the one
  before, and leads to the one that plays already.

`sim/seam_test.py` cuts a recording into files, in every format, and compares what comes out with the recording, sample by sample: also
where a button is pressed at that moment, with a slow card, with places that nobody can read, and with files of a single sample.
`os/host/audio_test.c` does so with the real queue.

## The decoders

| Kind | Source | Bytes | Stack |
|---|---|---|---|
| MP3 | `mp3.c` with minimp3 | 16,644 | 17,400 |
| MP2, MP1 | `mp2.c` with the parts of minimp3 that `mp3.c` leaves out | 6,356 | 2,000 |
| AAC, MPEG-4 | `aac.c`, `m4a.c` | 13,264 | 1,500 |
| FLAC | `flac.c` | 13,032 | 700 |
| Ogg Vorbis | `vorbis.c` | 20,426 | 14,600 |
| Windows Media Audio | `wma.c` | 20,052 | 9,600 |
| Monkey's Audio | `ape.c` | 17,556 | 5,300 |
| WAV | `wav.c`, read together with `mp2.c` | 868 | 600 |

*Bytes* are code, tables and variables behind them, in 0.9.0; there is room for 20,480. *Stack* is what each says it needs, with a
reserve. The [equalizer](sound.md) needs 10,600 after that. If less is left, for example deep in the drawing of a list, `player_pump()`
waits for a better moment.

minimp3 is in the public domain; all others are this project's own. See [NOTICE.md](../../NOTICE.md).

## A new kind of file

It needs a `struct codec` (`codec.h`):

| | |
|---|---|
| `stack` | bytes of it that `frame()` needs |
| `open()` | looks at the beginning of `song_file` and fills in `song`. 0 = it cannot be played |
| `whole()` | would `frame()` find all it needs in memory? |
| `frame()` | the next samples; 0 = more of the file is wanted; -1 = it is not done yet. No call may take longer than about 10 ms |
| `find()` | the place in the file for a second |
| `by_time` | that place is exact |
| `more()` | or 0: may read elsewhere in the file before it is read on, for tables |

Then it has to be named in these places:

- `player.c`: its number, the endings in `kinds[]`, its first bytes in `kind_inside()`, `file[]` and `codec[]`; if it uses `song_wide`,
  also beside Vorbis and WMA in `begins()` (player.c: `few`)
- `os/Makefile`: `SRCS`, `PARTS`, and `LOADED`, the files that keep their texts; `os/link.ld`; `sim/Makefile`
- `tools/image.py`: `ADD`; `tools/test_nand.py`

A decoder may use the whole system. The system uses a decoder only through `song.codec`, as it may not be there.

## Memory

| | Bytes | |
|---|---|---|
| Its own place | 20,480 | code, tables, and its variables behind them |
| `codec_mem` | 19,200 | for its data; `open()` sets it up, as the last song has left its own there |
| `codec_more` | 7,176 | the same, but no controller reaches it: not for reading files into |
| `song_wide` | 4,608 | in use by Vorbis and WMA, and at another [speed](tempo.md) |
| `song_in` | 8,192 | the file, from `song.at` on. Another 48 bytes behind it may be read; what they are does not matter |

## Speed

Share of the processor at 96 MHz, with the equalizer. *Measured* on a player, with the equalizer of version 0.6; *counted* in an
emulator, by the times in the manual of the Cortex-M4.

| | Measured | Counted |
|---|---|---|
| MP3, 320 kbit/s | 34 % | 33 % |
| AAC, 128 kbit/s | 34 % | 32 % |
| AAC, 320 kbit/s | 40 % | 37 to 40 % |
| FLAC from a CD | 24 % | 25 to 26 % |
| FLAC, 96 kHz | 57 % | 61 to 68 % |
| Ogg Vorbis, 44.1 and 48 kHz stereo | | 31 to 37 % |
| WMA, 44.1 kHz stereo, without the equalizer | | 17 to 20 % |
| APE from a CD: Fast, High, Extra High | | 22, 40, 77 to 82 % |

So the count says rather too much for whole numbers, which FLAC and APE work with. More in [ogg.md](ogg.md#memory-and-time),
[wma.md](wma.md#memory) and [ape.md](ape.md#speed), and what [faster songs](tempo.md#what-is-too-fast) need. A song that needs more
than 75 % makes the processor run [1.5 or 2 times as fast](../DEVELOPING.md#the-speed-of-the-processor).

## MP3, MP2 and MP1

- **Length:** from the Xing, Info or VBRI header in the first frame, which is silent and left out. If its numbers cannot be right (the
  file was cut short, or several songs were joined), or there is none, the length is an estimate that gets better while the song
  plays.
- **Winding:** by the table in the Xing header, else by the average.
- **A frame counts** if it goes on from the one before and the next one follows it, or the file ends there. Everything else goes through
  minimp3's own search, so damage, tags in the middle and joined songs do no harm. If others follow further on, but not where the frame
  ends, something is missing in it (`mp3d_torn()`): it is left out, as decoded it would be as loud as can be.
- **MP2 and MP1** have a decoder of their own, as there is no room for both. Their rate never changes within a song, so length and
  winding are right to a frame (26 ms at most).

## FLAC

One or two channels, 4 to 24 bits, blocks of up to 9216 samples.

- A block holds one channel after the other, and there is no room for both. So the first is unpacked and kept, 16 bits of it in
  `codec_mem` and, in songs with more, the next 8 behind the decoder's code. The second is unpacked together with what is played, a piece
  at a time. All is exact until the two are combined; only then it is rounded to 16 bits. The block itself may be larger than `song_in`.
- Every block says which sample it begins with. So the time is always exact, and winding needs no table: `flac_find()` guesses a place,
  looks at the block there and guesses again.

## AAC and MPEG-4

AAC-LC with one or two channels, in blocks of 1024 samples. Of HE-AAC, which describes the highest tones in a few numbers, `aac.c` plays
all the rest: it sounds a little duller.

- `.aac` files are a row of blocks (ADTS). Length and winding go by the average.
- `.m4a`, `.m4b`, `.mp4` are boxes within boxes. Tables in them say where the sound lies, in chunks, often with pictures or text in
  between. `m4a.c` reads these tables a little ahead, through files of its own, while `song_file` goes on with the sound. Length and
  winding are exact.
- Files in fragments, as streaming sites use them, have no such tables and are refused.

## WAV

8, 16, 24 or 32 bits, or floating point with 32. Of whole numbers the upper 16 bits are played, floating point is rounded to 16. If the
header does not know its length, because a recording was cut off, everything up to the end of the file is sound.

## Titles

| File | Where song and artist come from (`tags.c` and the decoders) |
|---|---|
| MP3, MP2, AAC | ID3v2.2 to 2.4: Latin-1, UTF-16, UTF-8, also with the mistakes of old programs, and behind a large picture. ID3v1 at the end is left out of the song, and not read |
| FLAC, Ogg Vorbis | the comments in the file |
| MPEG-4 | the boxes that iTunes uses |
| WMA | the description in the file |
| APE | APEv2 or ID3v1 at the end, or ID3v2 in front |

Without a title the screen shows the name of the file. `player_artist` is filled in, but no screen shows it yet. The
[Library](library.md#tags) reads more names by itself, from all kinds of files, while another song plays.

## Tests

`sim/codec_test.py` compares every kind of song with ffmpeg, sample by sample: whole songs, going to a time, damage, the equalizer, and
halving. It has MPEG-4 files and MP3 tags as different programs write them (`sim/mp4.py`, `sim/id3.py`), and MP2 and MP1 from an encoder
of its own (`sim/mp2.py`). `sim/fuzz_test.py` damages all of them by the thousand. `sim/gap_test.sh` plays every kind from slow cards
while folders are opened, and stops at the first gap in the sound.
