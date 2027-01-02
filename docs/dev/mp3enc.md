# The encoder for recordings

- [What it does](#what-it-does) · [How it is used](#how-it-is-used) · [A file of the player](#a-file-of-the-player) · [Room and
  time](#room-and-time) · [How good it is](#how-good-it-is) · [Tests](#tests)
- Who uses it: [the Recorder](recorder.md#from-the-microphone-to-the-file) and [the radio](radio.md#recording)

`mp3enc.c` makes MP3 out of samples: MPEG-2 at 24 kHz with one channel for the microphone, MPEG-1 at 48 kHz with two for the radio, always
the same number of bytes a second. It is written after the standard (ISO/IEC 11172-3 and 13818-3) and has no code of other encoders in it.
`mp3enc_tab.h` has the window of the filters and the code words, which the standard gives.

## What it does

576 samples of each channel go in at a time, 24 ms at 24 kHz and 12 ms at 48. That is a *granule*; one of them makes a frame at 24 kHz, two
at 48.

1. **Lines** (`divide()`, `transform()`): 32 filters, and behind each a cosine transform with 18 values. Where a sound begins suddenly three
   short blocks take the place of a long one, so that no noise is heard before it. The filters run a granule ahead: so there is time to lead
   over.
2. **How much noise would nobody hear?** (`judge()`) For each band of the standard: what is loud hides something in its own band and in
   those beside it, tones less than noise, and for a moment also afterwards. From that follow the scale factors, and how many bits it would
   like to have.
3. **Rounding** (`search()`): all lines are rounded finer or coarser together until they take no more than the bits that are left. The last
   granule says where to begin. Mostly two or three tries are enough; more than twelve there are never.
4. **Bits** (`put_lines()`): an easy moment leaves bits over, and a difficult one may take them, up to 511 bytes at 48 kHz and 255 at 24
   (the *reservoir*). If both channels are much alike, their sum and difference are written instead of left and right.

What lies above 11 kHz, with two channels above 16, is left out: there the standard has no scale factor, and at these rates the bits do more
good below.

It works with + - * / and square roots only, and never joins a multiplication and an addition (`-ffp-contract=off`). So a computer makes the
same file as the player, to the last bit, and what is measured there is true here.

## How it is used

| | |
|---|---|
| `enc_open(e, hz, channels, kbps)` | into memory of the caller, `ENC_BYTES(channels)`. 0 = there is no such rate |
| `enc_add(e, pcm)` | 576 samples of each channel, in turn; 0 = silence. Returns how many bytes of `out[]` are ready: 0, or whole frames |
| `enc_taken(e, bytes)` | after these have been copied. Before the next `enc_add()` |
| `enc_rest(e)` | before a pause and at the end: the frames that wait are filled up, and everything is ready. What came last is only in them after two frames of silence |
| `enc_info(e, to, frames, bytes)` | the first frame of a file, which says how long it is |

A frame may use what those before it have left over, so it can be decoded only after them. After `enc_rest()` it cannot: what follows stands
for itself.

## A file of the player

| Bytes | |
|---|---|
| 16,384 − one frame | an ID3 tag with nothing in it. So the sound begins with a sector and with a page of the built-in storage, as with [WAV](recorder.md#from-the-microphone-to-the-file) |
| one frame | silent, and in it `Info`: how many frames follow and how many bytes. Until the recording has ended it is only silent: a wrong length would be believed. Then a player finds the length by the size |
| the rest | frames of one length: 3 bytes for each kbit/s. All of them last 24 ms |

After a pause the memo goes on with a new frame. What waits for a complete unit or page is filled with frames without sound, of 160 kbit/s:
the longest there are at 24 kHz, so few of them are enough. As not all frames have the same length then, `Xing` stands instead of `Info`.

## Room and time

| | |
|---|---|
| Code and tables | 13,260 of 13,312 bytes (`ENCODER_PLACE`), behind the radio in the decoder's place. A third of it are tables |
| Memory | 9,812 bytes for one channel, 15,832 for two; 616 of the stack |
| 24 kHz, one channel, 48 or 96 kbit/s | 11 % of 144 MHz; the longest granule 4.4 ms |
| 48 kHz, two channels, 128 to 224 kbit/s | 36 to 40 % of 144 MHz; the longest granule 7.6 ms |

The times are counted in an emulator with what the processor's manual says each instruction takes, for the player's own build. Most of it
takes music with hard drums, or beats on the hiss between two stations, at 224 kbit/s. With [two cycles for each](../DEVELOPING.md) it is 14
and 44 to 49 %.

## How good it is

Noise against what the sound hides (the lower the better), measured for all encoders by the same rule, and how large a part of all bands has
3 dB more than that:

| | This one | LAME 4.0, `--cbr` |
|---|---|---|
| Speech, 48 kbit/s | −2.6 dB, 7.6 % | −2.3 dB, 10.3 % |
| Speech, 96 kbit/s | −11.6 dB, 0.8 % | −11.5 dB, 1.0 % |
| Speech and music, stereo, 128 kbit/s | −6.3 dB, 0.8 % | −5.8 dB, 0.9 % |
| the same with 192 kbit/s | −10.6 dB, 0.1 % | −11.6 dB, 0.0 % |

## Tests

| | |
|---|---|
| `encoder` | nine sounds, five rates: `ffmpeg` and `mpg123` may have nothing to say, the length has to be right, and the sound as near to what went in as it was when the test was written. Cut off anywhere, with pauses anywhere, of any length |
| `host` | `encoder_test.c`: sounds that change as wildly as they can. It keeps to its memory and its frames, and makes the bytes whose sum stands in the test |
| `arm` | the same on an emulated Cortex-M4: the same sum |
| `memo`, `tape` | what is in the file is what the encoder got and made, whatever happens meanwhile |
| `memotest` | the system as it is built for the player records in an emulator |
