# The picture of the music

- [Two looks](#two-looks) · [The volume](#the-volume) · [What the second one shows](#what-the-second-one-shows) · [How a column is made](#how-a-column-is-made) ·
  [Memory and time](#memory-and-time) · [How it is called up](#how-it-is-called-up) · [Tests](#tests)

For the one who listens: [Play music](../MANUAL.md#play-music).

## Two looks

| | The first | The second |
|---|---|---|
| Shows | how loud 24 pitches are now, the wave of the sound, how much of the song has been played | what was heard in the last three seconds: time, pitch and loudness |
| Source | `viz.c`, always there | `coverviz.c`, a part that is read when needed |
| Gets the sound in | `viz_wave()`, and `bands()` in `player.c` | `hear()` |
| Draws a line of the display in | `viz_row()` | `row()` |
| Ground | the wallpaper | the plain colors of the theme: the wallpaper's place in memory has the part |

Both get the piece of sound that is heard at that moment, at most 1,152 samples, and not the one that was just decoded. And both are drawn
in strips of 20 lines, as many as the time allows after the sound has all it needs ([nowplaying.c](../../os/src/shell/nowplaying.c), `np_levels()`). A new
player shows the first one, until **VOL** is pressed; `set.viz` keeps the choice.

The radio has [a picture of its own](radio.md#its-picture).

## The volume

While it is changed, it stands in the first look, for a second after the last press (`in_picture()` in [told.c](../../os/src/shell/told.c)). The
title line has it on all other pages, and with the second look.

- **30 steps, each in line with a ray**, from the lower left over the top to the lower right, so the scale needs no angles of its own. Beyond the
  limit for the volume there are none.
- The rays are two thirds as long meanwhile. They, the wave and the orbit go on.
- The core is empty for the number, in the figures of a title, two and a half times as large.
- **At once:** after each press `title_line()` draws the title line and all rows of the scale, in 10 ms. So the picture goes on beside a button
  that is held. What else has changed, the rays below the scale, comes with the next picture; in a pause there is none, and all rows are drawn.
  The next picture alone would be there soon enough beside an MP3, but beside a heavy FLAC only a fifth of a second later.
- **It keeps nothing of its own.** Each drawing looks whether the volume is being changed (`vol_on`), so a page that opens or closes meanwhile is
  right by itself.

## What the second one shows

- **Upwards the pitch:** 104 lines of a semitone each, from E1 (41 Hz, the lowest string of a bass) in line 121 of the display up to 15.8
  kHz in line 18. An octave is 12 lines everywhere, so a tune keeps its shape, wherever it is played.
- **To the right the time:** each piece of sound is a new column at the right edge, 26 ms at 44.1 kHz and 24 ms at 48. The whole width is
  3.3 seconds. The newest eight columns glow, the oldest 32 fade away.
- **As light the loudness:** 16 steps of 3.4 dB, from the ground over the accent of the theme and its glow to the color of its text. The
  full light belongs to the loudest of the last seconds, so a quiet song is as bright as a loud one; silence stays dark (`SILENT`).
- **A faint point at each C**, twice a second. So one sees that time passes in a silence, too.
- **The line below** says how much of the song has been played.

A voice draws bows, one above the other. A drum is an upright line, a cymbal a short one at the top, a kick falls from the middle to the
ground. A chord is a bundle of straight lines.

## How a column is made

One spectrum cannot do it: a short piece tells well *when* something sounds but not at which pitch, a long one the other way round. The ear
does both, the first with high tones and the second with low ones. So there are three spectra, each of 512 samples:

| Rows | Samples | Resolution at 44.1 kHz |
|---|---|---|
| above 2.1 kHz | the piece itself, two halves after each other, added | 77 Hz, 13 ms |
| below 2.1 kHz | a quarter of the rate | 22 Hz, 46 ms |
| below 540 Hz | a sixteenth of the rate as well | 5 Hz, 190 ms |

- `slower()` takes three of four samples away, after a filter with 16 values that lets nothing through that would come back as a wrong tone
  (47 dB less). It runs twice.
- **Each half has 576 samples.** Those behind the 512th are added to the first ones, which changes nothing at the pitches that are looked at. The
  ends are faded, or a tone would light rows beside its own, but only to 4 % of the middle. With less, a click of a millisecond would be missing
  above 2.1 kHz if it fell between two halves; with more, tones get a halo.
- **Below 540 Hz** both spectra count: the darker of the two is drawn, three columns later than the rest. A tone is dark beside its pitch in
  the slow one, and before its beginning in the fast one, so what is left is sharp in both directions. Until then the faster one is shown
  alone.
- `spectra()` works out two spectra at once, one as the real and one as the imaginary part, and gives sums: `z[i]` is the power of all that
  lies below the frequency `i`. A row takes the difference between its two edges, however narrow or wide it is.
- What is louder than the loudest so far raises `v.top` at once. That goes down by 0.07 dB with each column, 2.7 dB in a second.
- It also gives the 24 bars of the first look, so that this one is right at once when it comes back.

Songs with a slow rate have fewer columns in a second: 19 with 22,050 Hz, 7 with 8,000 Hz.

## Memory and time

| | |
|---|---|
| The part | 2,212 bytes of code, 8,460 of variables, together 10,672 of 10,752. It lies where the wallpaper is otherwise, and [the parts for covers](covers.md#parts-that-take-turns) |
| What was seen | 52 × 128 bytes: 4 bits for each point |
| Stack | 5,528 bytes, while it hears |
| Always in memory | 44 bytes of code, no variables. The first look is compiled for size, all 1.6 KB of it, and quicker than it was with `-O2` |

Counted in an emulator with the times in the manual of the Cortex-M4, at 96 MHz:

| | The first | The second |
|---|---|---|
| A piece of sound | 2.7 ms | 2.8 ms, 10.7 % of the processor |
| All lines of a picture | 11.9 ms, with the volume 14.1 ms | 5.1 ms |

In the simulator, with such times, both reach 38 pictures a second beside an MP3 of 320 kbit/s: one for each piece of sound. Beside a FLAC
with 96 kHz and 24 bits it is 25 with the first look and about 40 with the second.

## How it is called up

`np_wake()` in `shell/playing.c`: **VOL**, once for each press, however long it is held. On a player without buttons for the volume that is only so
while the song pauses, like the menu on **M**. Soon after a song has begun, "M Menu, VOL View" stands at the top for a moment, once after
switching on.

`cover_top()` answers `THE_VIZ` for this page, and `cover_step()` brings the part (`covers.c`). As soon as another page is drawn,
`covers_look()` gives the place back to the wallpaper. So the song's menu, the power menu and all lists look the same with both, and after
them the picture begins anew at the right. If the part cannot be read, the first look stays.

Under a song from Find music the Library's program has the same place (`app_aside()`). While it writes down the rest of a long list there, the
first look is drawn, on the ground of the second one, and after that this begins anew. In a pause the Library waits (`to_work()`), so
that the picture stays.

`cover_part == A_VIZ` tells whether it is there: only then may somebody call `VIZ_PART`.

## Tests

`sim/view_test.py` (`view` in `tools/test.sh`): tones by chance in their rows, how wide one is, faint ones, clicks, a sweep, every rate from
8 to 96 kHz and every kind of file; the picture moves by whole columns only; VOL pressed and held, with and without buttons for the volume;
what is kept, on the card and in the clock; a part that cannot be read; over the Library; all pages around it pixel by pixel.
