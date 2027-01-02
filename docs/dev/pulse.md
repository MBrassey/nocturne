# Pulse

- [Rhythm](#rhythm) · [Notes](#notes) · [Voices](#voices) · [Echo, hall and what comes last](#echo-hall-and-what-comes-last) ·
  [Whole numbers](#whole-numbers)
- [The picture](#the-picture) · [Buttons and movement](#buttons-and-movement) · [The file](#the-file) · [One minute as a file](#one-minute-as-a-file)
- [Memory and time](#memory-and-time) · [Tests](#tests) · [Still open](#still-open)
- What it does: [the manual](../MANUAL.md#play-with-rhythms)

| File | |
|---|---|
| `os/src/pulseapp.c` | the program: what is chosen, the queue of the sound, the second page, the sensor, the file |
| `os/src/shapes.c`, `shapes.h` | the picture |
| `os/src/synth.c`, `synth.h` | the instrument: from a pattern to samples. It knows nothing of the display or of buttons |
| `os/src/minute.c`, `minute.h` | one minute of a pattern as a file |
| `os/src/patterns.h` | the twelve patterns that come along |
| `sim/instrument.c` | the instrument alone, for the tests |
| `sim/pulse_test.py`, `sim/pulses.py` | the tests; the format of the file |

The program lies where all programs do. The instrument and the recording are a part of their own, in the place of the decoders: Pulse has
the sound for itself (`alone` in `app.h`), so no song needs that place.

## Rhythm

A bar is a number of 32 bits that runs over once (`synth.at`). Each sample adds `synth.step` to it. A shape with n corners has the same
number times n, and whenever that runs over, a corner has passed the top. So all shapes come from one clock and can never drift apart,
and 3 against 4 against 7 needs no common grid.

The instrument works in blocks of 32 samples. `turn_on()` finds out whether a corner falls into the block, and at which of its samples: the
note begins there, whatever the display does. In all numbers of corners and all tempos a corner is one sample off its place at the most, and
the tempo is right to 5 millionths.

The bar begins anew with Play. If tempo or corners change, it goes on where it is.

## Notes

What a shape plays is a row of steps above a chord (`synth_tunes`), and goes on where it was with the next round. So a row of seven steps
over four corners is another melody in each bar. The steps count in a scale of seven tones (`synth_moods`): five of the eight are the usual
ones, one is lydian, and two have only five tones and repeat them. Each comes with four chords, one for a bar, or for two bars at a high
tempo. All shapes use the same scale and chord. That is why everything somebody can choose sounds good together.

Drums ignore the melody. Only the large drum follows the key.

## Voices

| | Voices | How |
|---|---|---|
| Two waves, one of which bends the other (FM), up to two such pairs | Drum, Wood, Drop, Piano, Bell, Glass, and a part of Snare, Cymbal and Bass | the more it bends, the more harmonics; that falls faster than the loudness, as with things that are struck. The pitch may fall at the beginning |
| Two or six saws beside each other, through a filter with a peak | Bass, Synth, Chord | the filter closes while the tone sounds |
| Noise through the same filter | Snare, Cymbal, and the beginning of Drum and Wood | |
| A string (Karplus and Strong, 1983) | Guitar | noise goes round in a line of memory and gets duller each time |

Nothing may be heard that is not meant, and what lies above half of the rate would come back as a wrong tone. So the saws come from
tables, one for each octave, whose highest harmonic stays below it, and `begin()` lets an FM pair bend only as far as its harmonics have room.

Sixteen notes sound at once. If a voice has more of them than it may (`most`), the oldest one is gone within 4 ms. After a change of voice or
scale, the notes of before fall to a third within 50 ms, as they would not go with the new ones.

The loudness of the voices was measured (LUFS, as for radio programs) and made equal; the numbers in `voices[]` contain that. The first
corner of a bar is a little louder than the others, and all of them vary by up to 8 %.

## Echo, hall and what comes last

Both work with half the rate, which saves half of their time and memory. Nobody hears it, as an echo has no highs in nature either.

- **The echo** goes from one side to the other and keeps the time of the bar: a sixteenth, or a shorter part of it where that is longer than the
  memory (313 ms). A new tempo fades it out and in again.
- **The hall** has the structure of a plate by J. Dattorro (Effect Design, 1997): four short lines spread each sound out, two long
  ones that lead into each other keep it.
- What moves the player to the side moves a filter over all: open to the right, closed to the left.
- **The limiter** takes away what is louder than 0.9 for a while. Single peaks are rounded by a curve and not cut off. Below 14 Hz nothing gets out,
  as that would only move the cone.

The twelve patterns are between -17.5 and -13.6 LUFS, and never reach the largest number there is.

## Whole numbers

A first form with `float` took 60 % of the processor at 144 MHz. The processor multiplies two numbers of 32 bits and adds the upper half
to a third in one step (`smmla`), and it takes from a table in one step what `float` needs three for. So all that runs for each sample is in
whole numbers, and `float` only prepares a block or a note. At the top of `synth.c` stands how large 1 is in which part.

What goes round in the lines of echo and hall loses its rounding always towards 0. Otherwise something very faint would never end, and the
player could not know that nothing sounds any more.

## The picture

Lines of light with soft edges, 126 rows of them, up to 33 times a second. `shapes_look()` notes where everything is, and `shapes_part()`
gathers the light of each row in one number per pixel: how much, and how much of it is of which shape. Only then it becomes a color. So
lines that cross get brighter, and nothing is drawn twice.

- What sounds is seen when it is heard: `hears()` counts back what still waits in the queue, and over Bluetooth 180 ms more.
- A corner that sounds sends out a ring, and the two edges beside it flash. That happens at the top, so the picture begins in the lower part of
  the title's line: nothing stands there in the middle. While that line says something, the picture begins below it.
- One corner is a dot on its ring with a tail.
- A picture is only begun while more than one piece of sound waits (`tick()`). If the processor has too much to do, the picture gets slower and never
  the sound.

## Buttons and movement

`kept.sel` goes down through everything that can be changed: the shapes from the outermost to the innermost, the pattern, and the rows of the
second page. Next and Previous always change what is chosen, and Play starts and stops. Only the last two rows do something instead of having a
value: there Play does it, as in every list, and Next as well. Otherwise somebody who presses it on "Record 1 minute" would take the silence of a
pattern that has been stopped for that of a recording.

Whatever is changed in a pattern that came along makes an own one of it (`edit()`). There are ten places. When all are taken, nothing makes
way by itself.

The sensor is read by `steps.c` 25 times a second. `feel()` looks at what that finds:

- **Shaken** is twice within half a second more than 1.5 g away from the average, and not while somebody walks. `surprise()` throws the dice, but within
  limits: low voices inside, high and distant ones outside, no two shapes with the same number of corners.
- **Leant to the side:** 12 degrees do nothing, from about 50 on it is all. How the player has been lying for 3 seconds counts as straight.
- In the dark and with the buttons locked both are off.

Which of the sensor's numbers points where says `tilt.h`.

After headphones were pulled out only Play lets the loudspeaker sound, no other button and no shaking: `guard_must_pause()`.

## The file

`A02OS.PUL`, [where `own_file()` says](storage.md#what-the-player-remembers): `struct kept` of `pulseapp.c`, twice, 512 bytes
apart. They are written in turn, each with a number that grows and a sum. So one of them is always whole. It holds the ten own patterns, which
of them there are, and what was chosen last. It is written 1.5 seconds after the last change, unless the player's own storage would take
seconds for that (`nand_due()`): then when nothing sounds any more.

- **Before it is written it is read** (`copy_at()`), as it may be another one than when the program opened: a card has come, or could not be
  read then. Its patterns stay (`join()`). One whose place is taken gets another, and if there is none "Delete one first" is said, and the file
  stays as it is until there is. So patterns wander from one card to another, and none is lost. The new copy never goes over the later one of the
  two, also after a save that went wrong.
- **The card** is looked for by the program itself (`look_for_card()`), before it saves and before it records: the shell only does so while no
  program is at work, and this one is as long as it sounds. What could not be kept is tried again every three seconds, and when the program is left.
  So whoever reads "Insert an SD card" and does so loses nothing.
- **From an earlier version:** if there is no such file where `own_file()` says, the other storage is asked once, when the program opens.

Without a storage it is said once that nothing can be kept, and again when something could be kept meanwhile. The spare registers of the clock have no room for a pattern.

## One minute as a file

`minute.c` lets the instrument play as many whole bars as come closest to a minute, and then ring out. Nothing is heard meanwhile, as it
goes as fast as it can: in the simulator in about 35 seconds. The file goes to the recordings, with the name of the pattern and a number, in 44.1 kHz.
It is written in pieces of 8 KB that begin where a page of the player's own storage or its half does, so the header has 8 KB, too. If it is
ended early, or if there is no more room, nothing of it stays. An alarm waits for it.

## Memory and time

| | |
|---|---|
| The program, its variables | 10,688 of 10,752, and 11,188 of 14,000. In these are the tables of the saws (7,424), as there is no other room |
| The instrument with the recording, their variables | 18,720 of 20,480 |
| Strings, the left side of the echo, the right one with a part of the hall, two more parts of the hall | `codec_more`, `more_buf`, `codec_mem`, `song_in` and the end of `shared_buf`: what decoders and songs need otherwise |
| The queue | six pieces of 512 samples in `shared_buf`, 70 ms |
| Always there | the tile and its sign, about 140 bytes |

Measured in the emulator, in cycles for each sample, without waiting for the memory and without the equalizer:

| Aurora | Vega | Atlas | Sakura | Lyra | Pulsar | Prism | Orbit | Nova | Zenith | Halo | Comet |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 882 | 943 | 982 | 990 | 1,008 | 1,026 | 1,075 | 1,076 | 1,184 | 1,187 | 1,186 | 1,260 |

1,000 of them are 31 % of the processor at 144 MHz, which `speed.c` chooses by itself. The worst piece takes 45 %, right after a
change of the pattern. A picture takes 10 to 13 ms of drawing, and 3 ms to be sent.

## Tests

`sim/pulse_test.py` (`tools/test.sh pulse`), with SEED= for other patterns, moments and buttons:

- **The instrument alone:** corners at their samples; patterns of any numbers, changed while they sound, with everything that the compiler can check;
  loudness, sides and peaks of the twelve.
- **The program:** all buttons and rows, headphones and Bluetooth, the dark, locked buttons, alarm, sleep timer, power menu, a slow player.
- **Its file:** spoiled in many ways, ten patterns, no storage, a card that is locked or full, the power gone while it is written; a card that comes
  later, with patterns of its own, or after it was asked for.
- **Recordings:** header, length and loudness; ended by buttons, by the card, by a full storage.
- **Movements** that are made up: shaken, leant, nudged.
- Any buttons at any moment.

The simulator counts each gap in the sound. `PULSE=` is what a piece of sound costs there, in microseconds at 96 MHz (6,000; at 15,000 there is still
no gap), `DRAW=` a strip of the picture.

## Still open

- Nobody has heard it on a real player yet. The loudness of the voices was balanced for headphones; the small loudspeaker has no bass.
