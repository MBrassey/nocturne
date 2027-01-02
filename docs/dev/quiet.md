# The noise filter for recordings

- [What it does](#what-it-does) · [Room and time](#room-and-time) · [How good it is](#how-good-it-is) · [Tests](#tests)
- Who uses it: [the Recorder](recorder.md#how-it-is-recorded), if somebody has switched it on

`quiet.c` takes away what hums, hisses or roars all the time, and leaves the voices. `quiet_open(q)` begins, `quiet(q, x)` takes 256 samples
and puts the result in their place: 24,000 in a second, one channel. What comes out is 256 samples late, a hundredth of a second.

## What it does

1. **Taking apart.** 512 samples, half of them from the time before, get a window of half a sine and become 257 frequencies, 47 Hz apart
   (`transform()`: 256 complex numbers, four at a time). That happens 94 times a second.
2. **What is noise?** What is there all the time. For each frequency `left()` estimates how probable a voice is from how far it stands out
   from the noise so far. As much as it is not, the noise follows what is heard. So a noise that begins later is gone after two seconds, and
   a word does not count as noise. The first tenth of a second is taken for noise: that is the time in which the finger leaves the button.
3. **Turning down.** How much is left of a frequency depends on its distance to the noise, now and a moment ago. With the past in it, what
   is left of the noise does not chirp. Nothing goes down by more than 14 dB: a little of the room has to stay, or the voices would stand in
   holes.
4. **Together again**, with the same window. If nothing is turned down, the two halves add up to what was there.

What lies below 70 Hz goes, too: nobody speaks so low.

The two rules come from T. Gerkmann and R. C. Hendriks, *Unbiased MMSE-based noise power estimation with low complexity and low tracking
delay* (2012), and from Y. Ephraim and D. Malah, *Speech enhancement using a minimum mean-square error log-spectral amplitude estimator*
(1985). The logarithm and the integral in them are replaced by short formulas that are right to 0.03 dB.

It works with + - * / and square roots only, and never joins a multiplication and an addition (`-ffp-contract=off`). So a computer gets the
same samples as the player, to the last bit.

## Room and time

| | |
|---|---|
| Code | 2,144 of 2,560 bytes (`QUIET_PLACE`), a part of its own in the place where the radio is at other times |
| Memory | 6,916 bytes in `codec_more`; 180 of the stack |
| 256 samples | 152,801 cycles: 1.1 ms at 144 MHz, 10 % of the time |

The time is counted in an emulator with what the processor's manual says each instruction takes. With [two cycles for
each](../DEVELOPING.md) it is 15 %. Together with [MP3](mp3enc.md#room-and-time) of 96 kbit/s that makes 21 %, or 29.

## How good it is

Eight short recorded announcements, one after the other, with each of these noises added. First how much quieter the pauses are, then how much
nearer the result is to the voice alone where somebody speaks (the mean of pieces of 20 ms):

| | Pauses | Noise 20 dB below the voice | 10 dB below | 5 dB below | As loud |
|---|---|---|---|---|---|
| Hiss | −13 dB | 3.5 dB nearer | 7.0 | 8.3 | 9.2 |
| Pink noise, like that of a waterfall | −16 | 2.5 | 5.8 | 7.0 | 7.9 |
| The hum of the mains | −20 | 5.3 | 7.9 | 9.0 | 9.2 |
| A fan | −16 | 2.3 | 5.1 | 6.1 | 6.8 |
| A car | −15 | 2.0 | 4.1 | 5.3 | 5.8 |
| Many other voices | −5 | 0.7 dB farther | 1.0 | 0.6 | 1.3 |

- **The noise becomes quiet, but words are not easier to understand.** How well they are understood (STOI, from 0 to 1) stays the same
  within 0.02 for all noises but other voices: there it loses up to 0.04 if they are as loud. No filter of this kind can do more, as it
  cannot tell one voice from another.
- **A voice alone** stays as it is: what is changed lies 26 dB below it, and it is not louder or quieter by more than 0.03 dB.
- **Music** loses what sounds for long: it is 2 dB quieter and no longer the same. That is why the filter is off until somebody wants it.
- **A single loud tone** counts as noise after some seconds.

That is measured with sounds from files. The player's own microphone has not been heard with it yet.

## Tests

| | |
|---|---|
| `quiet` | the filter by itself (`sim/filter`) with a made-up voice and four noises, 5, 10 and 20 dB below it: the pauses, the distance to the voice; a voice alone, one that begins at once, a noise that begins later, the loudest there is |
| `memo` | recordings with it, on both storages, slow ones and with pauses: the file has to hold exactly what the filter makes of what the microphone gave, sample for sample |
| `memos` | switching it on and off |
| `memotest` | the finished system in an emulator, with the filter's code read into its place |
| `host`, `arm` | `quiet_test.c`: wild sounds; it keeps to its memory, and an emulated Cortex-M4 gets the same samples as a computer |
