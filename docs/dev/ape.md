# Monkey's Audio

- [The file](#the-file) · [From the bytes to sound](#from-the-bytes-to-sound) · [Speed](#speed) · [Winding](#winding) ·
  [Memory](#memory) · [Tests](#tests)
- What every decoder has to do: [Songs](decoders.md)

`os/src/ape.c` is the decoder. Everything in it is this project's own, see [NOTICE.md](../../NOTICE.md).

## The file

A header, a table with the place of every frame, the header of the WAV file, the frames, what the WAV file had behind its sound,
and tags. The header has two forms, up to version 3.97 and since 3.98.

A frame has 73,728 samples, at Extra High four times as many, and so have all frames of versions 3.95 to 3.97. It can be unpacked on
its own, but only from its beginning. In front stand its checksum and, where they are needed, two remarks: "silence" and "the same
on both sides". The bytes of all frames are one row, of which each four stand in reverse order.

`ape_open()` looks for titles in an ID3v2 tag in front (`tags.c`) and in APEv2 and ID3v1 at the end. What is long there, as pictures
are, is skipped and not read. The table is only read when winding, and only the entry that is needed, with the next ones in case
it makes no sense (`ape_more()`).

## From the bytes to sound

A block of 192 samples goes through all steps at a time; six blocks are a piece for the player.

1. `unpack()` and `numbers()`: a range coder gives a number for each sample. First comes how many whole steps it has, by a fixed
   table, then the rest, evenly spread over a step. How large a step is follows from the average of the last numbers.
2. `filter()`: none at Fast, one with 16 taps at Normal, with 64 at High, one with 256 and one with 32 at Extra High. Each guesses the
   sample from the ones before it. What was missing in the guess says in which direction all taps go a little for the next one.
3. `quickly()`: a last guess from the last sample of both channels and from four differences between the ones before, with nine taps
   that learn, too. Then a simple fixed filter, two sides made of a middle and a difference, and the checksum.

**`learn()`**, the assembler text behind `filter()`, takes most of the time. The plain way fetches, uses, moves and stores each tap for
each sample. With two taps in a register that takes three cycles for each at best, and at Extra High that would be the whole processor.
`learn()` makes four samples in one go and gets by with 1.3 cycles. In which direction the taps go after each of the four is known
before, as it only depends on the signs of the numbers. So all four moves are made as one: it is one of 16 sums, which are prepared
once for each group of four samples that enters the filter. The guesses for the second to fourth sample need the moves before
them, which they miss that way; what is missing is a sum of samples times moves, which is kept up to date. The last four taps
meet samples of the same group and are treated one by one. If a tap may leave its 16 bits, which it does in very loud songs,
`beyond()` works out what that changes.

**`quick()`** is the third step for two channels, in assembler as well. The four differences lie in pairs that are two places apart, so
a pair that was stored for one sample serves for the next one as well, with the other two taps. 24 bits are split into two halves
of 16. If something has no room, nothing is changed and `carefully()` does the block again, in C and slowly. That is rare in
music; but songs with 8 bits, with one channel, and of versions 3.93 and 3.94 always go there.

**Two kinds of sums**: programs 5.01 to 8.51 added up 24-bit samples with 64 bits, all others with 32, and the file does not say
which. Nearly always it comes to the same. From the first block on where it does not, both are followed (`a.ways`), until one of them
leads out of the 24 bits, or to the right checksum. After that it is known for the rest of the song.

**Damage** soon makes the numbers leave their range: in 90 tries with real songs that took 0.02 seconds at most. If not, the checksum
at the end of the frame tells. The song goes on with the next frame, whose place is in the table.

## Speed

Share of the processor at 96 MHz with the equalizer, for twelve real songs, some of them as loud as records get:

| | 44.1 kHz, 16 bits | 48 kHz, 24 bits | 96 kHz, 24 bits |
|---|---|---|---|
| Fast | 22 % | 28 to 31 % | 60 to 66 % |
| Normal | 34 % | 40 to 43 % | 85 to 91 % |
| High | 40 % | 47 to 50 % | about 103 %; 83 to 86 % at 88.2 kHz with 16 bits |
| Extra High | 77 to 82 % | about 90 %; 84 to 89 % with 16 bits | too much; about 174 % with 16 bits |

From 75 % on [the processor runs faster](../DEVELOPING.md#the-speed-of-the-processor): at 144 MHz two thirds of that are left, at 192 half.

It is counted instruction by instruction in an emulator, by the times in the manual of the Cortex-M4, and has not been measured on
the player yet. What the same count says to songs that have been:

| | MP3, 320 kbit/s | AAC, 128 and 320 kbit/s | FLAC from a CD | FLAC, 96 kHz |
|---|---|---|---|---|
| counted | 33 % | 32 and 37 to 40 % | 25 to 26 % | 61 to 68 % |
| measured | 34 % | 34 and 40 % | 24 % | 57 % |

So for whole numbers, which FLAC and this decoder work with, it says rather too much. No passage is much harder than the rest of its
song: the worst quarter of a second took 12 % more than the average at Fast, and 5 % more at Extra High.

`cost[]` in `ape_open()` has the cycles for a sample at each level. The equalizer takes 74 more, and halving a rate above 64 kHz takes 60
before it. What usually needs more than 90 % of 192 MHz is refused there, as reading the file and the screens need the rest; once it has been
measured, that limit is the one number to change. No call of `ape_frame()` takes more than about 8 ms (`a.blocks`).

## Winding

`ape_find()` goes to the frame that has the sample, and unpacks it from there without playing, if that takes less than 0.65 seconds
(`a.most`): always at the levels up to High, at Extra High for places less than a second behind the beginning of a frame. All
others would take up to five seconds. There the song goes on from the nearest beginning of a frame, but never one that lies in the
wrong direction, so that every press of the key gets somewhere. `tell()` says what time it is there.

## Memory

| | bytes | |
|---|---|---|
| Code, constants and variables | 17,544 | of 20,464 |
| `codec_mem` | 18,576 | what the taps of the 256 have met, with the 16 sums for each four samples |
| `codec_more` | 6,160 | the block, taps, the smaller filter, the table for the checksum |
| Stack | 4,956 | in `frame()` |
| The running system | 0 | |

## Tests

- `sim/ape.py` packs sound as the versions of the program have done it, as ffmpeg cannot: all levels, 8 to 24 bits, both kinds of
  sums, silence, tables and tags. Its frames were compared byte for byte with those of the original program 12.95.
- `sim/codec_test.py` compares ten files with ffmpeg's decoder and 49 kinds of small ones with what went in, to the bit. Tags,
  hostile headers and tables, what is refused, and winding are there, too. `sim/fuzz_test.py` has damaged files of every kind,
  `sim/gap_test.sh` a song that needs four fifths of the processor, and `sim/screen_test.py` the time shown after winding.
- The simulator runs the plain C form of the filters and of the last step. `os/host/ape_test.c` gives the assembler and the plain form
  the same numbers on an emulated Cortex-M4 and wants the same results: `make -C os arm-ape`, a part of `arm-test`.

Where the two differ, ffmpeg 9.0 is wrong: it rounds the sums of the filters with more than 32 bits, while the original goes round
at 32. That matters only in very loud songs with 24 bits at Extra High, and the checksum in the file tells who is right.
