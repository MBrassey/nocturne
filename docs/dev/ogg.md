# Ogg Vorbis

- [From the file to the sound](#from-the-file-to-the-sound) · [Code books](#code-books) ·
  [Songs in a file, and times](#songs-in-a-file-and-times)
- [Memory and time](#memory-and-time) · [Known differences](#known-differences) · [Tests](#tests)
- What every decoder has to do: [Songs](decoders.md)

## From the file to the sound

`os/src/vorbis.c` has everything. It was written from the description of the format by Xiph.Org, and all of its tables are computed.

1. `packet()` puts the parts of a packet together in `song_in`: the head of a page, or a page of another stream, is taken out by moving
   the part in front over it. So a packet is always in one piece, and needs no other memory. It may have up to 5,862 bytes (`MOST`), as
   the player reads on only while 2,048 are free.
2. `spectrum()` unpacks it on the stack: for each channel the floor (`points_read()`; in old files a filter, `filter_read()`), then
   the residue of both, whose codes `vectors()` adds up. `uncouple()` makes left and right of it, and the floors are multiplied in.
3. `transform()` turns the spectrum into sound by a Fourier transform of a quarter of the window's size. It leaves the half that is not
   just a mirror of the other. `circle()` makes the sines for that on the stack, anew for each block.
4. `blend()` fades from the block before over to this one. The window is a polynomial of those sines, not a table.
5. `vorbis_frame()` hands out pieces of 1152 samples. A block brings 64 to 2048: what does not fit stays in `rest`. Only the last piece
   is shorter. So the sound does not depend on when the file is read, not even behind the equalizer, which works piece by piece.

A block of 4096 in stereo would take 11 ms and more stack than there is: it is done in two calls, one for each channel. In between, the
spectrum of the second channel lies in `rest`, and the samples of the first in `side`.

Above 64 kHz the upper half of the spectrum is left out, which halves the rate and the work. `halved` counts how often. All times and
sizes are in what is left.

## Code books

They are what a Vorbis decoder needs memory for: every file brings its own, with 3,000 to 5,000 codes. The format gives each entry the
lowest code that is still free. So the codes follow from their lengths, if one knows the order, and `codes_open()` keeps only entry and
length in this order: 2 bytes for a code, 3 in books with more than 2048 entries. It finds the place of an entry at once, as at each
length at most one branch is free.

To read a code, its first bits lead through the table `first` to where such codes begin; from there it goes from one to the next.
`tables_open()` makes these tables when all else has its place: for up to 10 bits, or as many less as it takes to fit in. One bit less,
as in files of quality -1, costs next to nothing, and four bits less 1 to 5 % of the processor.

A vector is computed from its entry, not stored. `each` is how many values there are; if they are listed instead (type 2), `bytes`.

## Songs in a file, and times

A stream begins at `link[]`, its first sample is number `since[]` of the whole. `measure()` finds where it ends: from the end of the file
backwards, or, if other streams follow, by halving the part between. What lies behind the last page of all, a tag or damage, is no longer
looked at then. `follow()` remembers up to 32, `go_to()` finds the one with a time. Each stream that it meets for the first time takes 40
to 70 ms, so about 7 s if a recording of a hundred songs goes on near its end. Nobody has to wait for that with a button: `find()` opens
one of them, and as long as the time lies further on, `more()` goes on with one each time (`sought`). Meanwhile `frame()` says that it is
not done yet, and the player looks at the buttons in between.

For the length that is shown, `vorbis_open()` looks at up to four streams. Not while the end of another song is still heard, which is all the
time there is for opening this one (`song.follows`): then only the first is opened, and the length follows from the rate that its encoder
aimed at. A file with a single stream always has its exact length.

`page_before()` guesses where a time is, looks at the clock of the page there and guesses again. An hour takes 3 reads of 8 KB on
average and 21 at most. From that page on all is unpacked only as far as needed, until the sample that was asked for.

The first sample is found by adding up the blocks of the first page (`start_open()`): it may lie before zero, and is not played then. The
last page tells where the last block is cut off.

## Memory and time

| | |
|---|---|
| Code and constants | 14,924 bytes |
| Variables | 1,036 bytes, and 4,480 more for books (`SPARE`): nearly all that is left of the place for the decoder. When the code grows and `link.ld` says "too big", `SPARE` has to give way |
| Stack | 14,304 bytes in `frame()`, at most 472 in `open()`, `find()` and `more()` |
| Left by the system for books and blocks | 35,528 bytes: `codec_mem`, `codec_more`, `song_wide` and `SPARE` |

Of the memory that is always taken it needs nothing. The linker would put texts in quotes there (so they are arrays), and functions of the
compiler's library: 1.4 KB to divide times, which have 64 bits, and to make floats of them. `seconds()` and `share()` do that instead.
The first lines of `a02os.map` tell who asks for such functions: there should be none.

| Stereo, 44.1 kHz | blocks | their memory | codes | tables | left |
|---|---|---|---|---|---|
| quality 5 | 256 and 2048 | 8,192 | 7,899 | 9,408 | 7,552 |
| quality 10 | 256 and 2048 | 8,192 | 9,778 | 11,584 | 3,412 |
| quality -1 | 512 and 4096 | 20,480 | 7,137 | 4,628 | 1,244 |

The rest is what describes books, floors and residues. If a file has more codes, the tables shrink further. 4,630 files of games and
other programs, made by a dozen versions of libvorbis from 2001 to 2020, by aoTuV and by ffmpeg's own encoder, all fit. The tightest are
those of quality -1 in stereo, with room for about 2,000 codes more.

Of the processor, with the equalizer, by the speed test in QEMU:

| | | longest call | opening |
|---|---|---|---|
| 44.1 kHz stereo, quality -1 / 5 / 10 | 32 / 31 / 34 % | 7.0 / 5.9 / 8.0 ms | 29 / 34 / 42 ms |
| 44.1 kHz mono, quality 3 | 21 % | 2.9 ms | 29 ms |
| 48 kHz stereo, quality 5 / 10 | 34 / 37 % | 5.8 / 8.0 ms | 42 / 54 ms |
| 96 kHz stereo, quality 5 | 34 % | 3.0 ms | 35 ms |
| 64 kHz stereo, quality 5 | 44 % | 5.3 ms | 35 ms |
| old files with a filter as floor | 45 % | 8.5 ms | 50 to 75 ms |
| white noise, quality 10, 48 / 96 kHz | 46 / 62 % | 7.7 / 5.6 ms | 46 / 51 ms |

The equalizer's part of that is 10 % at 44.1 kHz, 11 % at 48 and 14 % at 64 kHz.

Reading from the card comes on top of that when a file is opened: 12 to 110 KB in 2 to 22 reads, and with a recording of several songs up
to 660 KB, as four of them are looked at. `wdt_feed()` is called at least every 11 ms meanwhile. In the simulator, `BOOKS=` is how long an
opening takes, in microseconds at 96 MHz, without the reading.

## Known differences

- Refused are blocks of 8192 samples up to 64 kHz (no encoder is known that makes them), more than one step of coupling, more than 255
  books, and books with more than 500 codes behind one entry of the search table: that would take too long.
- Packets of more than 5,862 bytes are left out. The longest in 482 files of all qualities and rates, up to 500 kbit/s, has 1,864.
- The checksum of a page is not looked at. A page that is damaged inside is unpacked as far as it makes sense.
- The end of a file that is cut off is played as far as there are whole packets, a little further than libvorbis plays it.
- Samples are rounded to 16 bits. Those of ffmpeg, before rounding, are 0.29 steps away on average and 0.6 at most.

## Tests

| | |
|---|---|
| `sim/ogg_test.py` | how packets lie on pages, beginnings and ends, short files, joined ones, other streams beside, names, exact places, what is cut off, damaged or no Vorbis; and streams with all that the format allows, made by chance |
| `sim/oggs.py` | makes and takes apart such files. `strange(seed)` is a stream by chance: books of every shape, both kinds of floor, all kinds of residue |
| `sim/codec_test.py .ogg` | usual files compared with ffmpeg, sample by sample, also after winding |
| `sim/seam_test.py` | songs that join each other, each in a file of its own or several in one (`chained()`), in the time that a player takes for them |
| `sim/fuzz_test.py` | damages all of them |
| `sim/gap_test.sh`, `sim/monkey_test.sh` | have Ogg songs among the others |

ffmpeg does not know all that the format allows (lists of values, for example, and some very deep books), and says so: such streams do
not count in the comparison. libvorbis does.

Not tried on a real player yet: play a file of quality 10 with 48 kHz over Bluetooth, with the equalizer on, and scroll a long folder
meanwhile; the same with one of quality -1; and wind a recording with several songs from the first into the last.
