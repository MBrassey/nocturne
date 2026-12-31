# Windows Media Audio

- [From the file to bits](#from-the-file-to-bits) · [From bits to sound](#from-bits-to-sound) · [Memory](#memory) ·
  [Times and places](#times-and-places) · [Tests](#tests)
- What every decoder has to do: [Songs](decoders.md)

`os/src/wma.c` is the decoder, `os/src/wma_tables.h` what belongs to the format. Everything in it is this project's own but the
tables, see [NOTICE.md](../../NOTICE.md).

## From the file to bits

An ASF file is a header, made of objects with a number of 16 bytes and a length each, and packets, all of one size. `wma_open()`
goes through the header once; objects may come in any order, hold others, and be unknown. If several streams of sound are
described, it takes the one with the highest rate that really has something in the packets. Anything in cipher, any other format
and nonsense in the numbers ends in "cannot be played" there.

The packets carry pieces ("payloads") of objects of all streams. `packet_head()` and `payload_head()` read their heads, whose
numbers take 0, 1, 2 or 4 bytes each. An object of the sound is made of units of one size (`align`).

`gather()` hides all that from the decoder: it moves what `song_in` already holds of the sound over the heads and over the other
streams, until as many bytes as are wanted lie at its front in one piece. So whatever comes after it works on one row of bits.
After 8 moves, which may be 46 KB, it returns -1 to go on later.

- A piece fits if it goes on where the last one ended, or begins an object whose number is the next. If not, something is missing:
  everything up to the next object is passed over (`lost`), and what was half there is dropped (`broken`).
- Packets of nearly every file begin with the bytes `82 00 00`. Where one is missing, the next one is looked for, so bytes left out
  or put in cost one or two packets.
- Some old encoders mixed the chunks of an object, so that a lost packet leaves many small gaps in place of a large one. Such an
  object has 11 KB or more, too much to put it in order in memory. So its packets are read once for every row of chunks, and
  the other rows passed over.

## From bits to sound

A frame stands for 512, 1024 or 2048 samples. Without the reservoir each unit is a frame. With it, a unit tells how many frames begin
in it, and the last goes on in the next one: `join_unit()` moves its bits up against that continuation, right to left, over the
head between them.

A frame has one block or several shorter ones, down to 128 lines. In a block come

1. which channels have anything at all, and whether they are middle and side;
2. how loud it is as a whole (`gain`);
3. at low rates, which of the high bands are only noise, and how loud (`noisy`, `loud`);
4. how loud each band is, with a code book (`scale`) or as ten numbers that describe a curve (`pair`). Shorter blocks may
   take over what an earlier one had, stretched to their own size;
5. the lines, as a level and the number of zeros before it. A code book has up to 1,336 of these pairs.

`spectrum()` makes the lines of one channel, `transform()` the samples (a cosine transform by way of a complex Fourier transform of
half the length, in place), `join()` fades the end of the block before into it. Wherever sines are needed they are made by turning an
angle step by step (`struct turn`): no tables, and the error of a sample stays more than 110 dB below the loudest line.

**Noise** is a fixed row of 8,192 numbers, laid down by the format. Where it begins depends on the number of the frame (`noise_from()`),
so that a song sounds the same after winding.

**The curve** is given by the product of five factors for each half of the numbers, for every line. `curve()` works out 64 lines at a
time; its highest point, which the format takes as the measure, is found in a step of its own (`highest()`).

## Memory

| | bytes | |
|---|---|---|
| Code and constants | 20,040 | of 20,464; 6.5 KB of it are tables |
| `codec_mem` | 17,296 | the state (912), and two rows of 2,048 numbers |
| `song_wide` | 4,608 | the first steps of the code books: a code of up to 10 bits (7 in the small ones) is found at once |
| `codec_more` | 6,006 | the longer codes |
| Stack | 9,304 | in `frame()`, 8 KB of it the spectrum of the second channel |
| The running system | 0 | |

Two spectra and what has to fade out of the last block would be 24 KB. It fits because each step uses what the one before has left:
one of the two rows holds the samples that are being passed on, and once they are gone the first channel is transformed in the same
place. The second channel lies on the stack for the moment it is needed. The other row has what fades out, the left channel from the
front, the right one from the back. So a block is decoded in three steps or more (`HEAD_OF_BLOCK`, `FIRST`, `SECOND`), and `frame()`
returns -1 between them. The longest step takes 9 ms, usual ones 5.

The code books are packed into 5,766 bytes: only the lengths of the codes and how they are sorted, as differences. The comment in
`wma_tables.h` describes it. `unpack()` lays them out when a song begins; opening one takes 9 to 40 ms and the time for
reading.

Share of the processor at 96 MHz, counted in the emulator. The equalizer adds up to 11 %.

| | |
|---|---|
| 44.1 kHz stereo, 64 to 320 kbit/s | 17 to 20 % |
| 48 kHz stereo, 320 kbit/s | 22 % |
| 22 kHz stereo, loudness as a curve | 9 to 19 % |
| The most that can be made: version 1, 48 kHz stereo, curve and noise | 38 % |

## Times and places

An object has a time in ms. Most encoders give it that of the first frame that begins in it, less a delay of one or two frames, but never
less than zero; others only count the bytes that have passed. `wma_open()` counts the frames of the first nine objects and keeps
by how much their times are off (`shift`). From then on `frame_at()` tells the number of the first frame in any object: by the
object's own number if all have as many frames, else by the time, rounded.

`wma_find()` guesses where in the file a frame is, looks at the object there, and guesses again: 5 to 10 reads of 1 KB, more with a
video between. It begins at least 8 frames before the place that is wanted, for two reasons: the first block needs the one before
it, and a shorter block may refer to a loudness that was sent some frames ago. A channel whose loudness is still unknown stays
silent. What is decoded before the place is not heard, and transformed only for the last two frames.

After a gap in the file the count starts anew at the next object, and has to be confirmed by the one after that (`count()`).

The length is the frame at which the last object begins and the frames in it. If the header says that the song ends up to three
frames earlier, it ends there (`limit`).

## Tests

- `sim/wma_test.py` (20 seconds) makes its own files with `sim/asf.py`, as ffmpeg's encoders only use a part of the format.
  `Sound(...).units()` writes a stream of bits with random but valid contents, `asf()` a file around it. 42 kinds of streams are
  compared with ffmpeg's decoder, 32 ways to write the file with each other, and 760 places in ten long files with the whole
  song. Damage, names, lengths and refusals are there, too. `wma_test.py places` runs only one part.
- `sim/codec_test.py`, `sim/fuzz_test.py`, `sim/gap_test.sh` and `sim/monkey_test.sh` have songs from ffmpeg's encoders.

What to know when comparing with ffmpeg: its first frame is only the fading in of the first block and is not part of the song;
with a reservoir it leaves out the last frame; and it counts the noise only in blocks that have something in them, while this
decoder goes by the number of the frame, which sounds alike but is not the same row of numbers.
