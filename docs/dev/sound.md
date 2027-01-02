# Sound

- [The queue](#the-queue) · [Volume](#volume) · [Headphones or speaker](#headphones-or-speaker) ·
  [The player's own sounds](#the-players-own-sounds)
- [Equalizer](#equalizer) · [Its numbers](#its-numbers) · [Its screen](#its-screen) · [Volume limit](#volume-limit) ·
  [Memory and time](#memory-and-time) · [Known limits](#known-limits) · [Tests](#tests)
- How a file becomes sound: [Songs](decoders.md). The way of the [radio's](radio.md) sound is another one

## The queue

`audio.c` sends stereo with 16 bits to the converter, by DMA. The channel starts again from its registers the moment a piece is over, so
the next one has to be in there before that.

- `q[0]` is heard, `q[1]` is in the registers, the others wait. `audio_pump()`, run by every `wdt_feed()`, moves them up, and asks the
  song (`player_pump()`) or the synthesizer (`chime_pump()`) for more.
- If nothing waits, silence goes into the registers. So running late is a short gap, not the last piece over and over. The gaps are
  counted in the health record (`underruns`). The silence is 256 samples long, 5 ms at 48 kHz, and repeats by itself. What comes next
  begins when it is over. If less than 64 samples of it are left, `audio_queue()` lets it end first, as the channel may have read ahead.
- So many pieces wait at most: `audio_most`. At another [speed](tempo.md) of the song fewer buffers go round, and `audio_queue(0, 0)`
  waits until there is room for a piece.
- `audio_halt()` stops and keeps the queue, for a pause; `audio_drop()` empties it; `audio_stop()` plays it to its end.
- `audio_ending` is set where a song is over and the next one is to join it ([how](decoders.md#one-song-after-the-other)). That one may be
  late: running out is no gap then, and `player_pump()` is asked for more only when nothing waits behind the piece that is heard.
- If the channel does not move for half a second, it is set up again. After ten times in a row the watchdog restarts the player.

**No clicks.** A sound that is cut off, or begins in the middle, clicks. So `audio_halt()` lets it fall to silence within 3 ms before it
stops the channel, up to 10 ms later, and what goes on, or was wound to, rises as softly (`audio_start(hz, 1)`). That happens in the queued
pieces themselves. The beginning and the end of a song stay as they are in the file, unless there is a step between two of them (`join()` in
`player.c`).

The converter takes the rates that `audio_divider()` can make from its clock: 8, 11.025, 12, 16, 22.05, 24, 32, 44.1, 48 and 64 kHz.

## Volume

Every change goes through `apply_volume()` in `shell/loudness.c`: 30 steps for the converter. Headphones with a volume of their own get the step
over Bluetooth instead, and the converter stays at one level. In the last 20 seconds of the sleep timer `fade` takes it down.

## Headphones or speaker

`route.c` decides where the sound may go and knows nothing of the hardware; `guard.c` gives it the readings of the wire and switches the
speaker's amplifier.

- The speaker comes on only for a Play with nothing in the jack. It goes off when headphones are put in, and stays off when they are
  pulled out or when Bluetooth headphones are lost.
- A change of the jack counts after 40 ms and 8 readings in a row. The buttons share that wire: while one is held, nothing is known
  about the jack, so nothing changes.
- The amplifier rests while a song or the radio is paused.
- Only an alarm is heard from the speaker whatever is connected (`guard_loud`).

## The player's own sounds

`chime.c` makes them while they play: a sawtooth synthesizer with two oscillators slightly out of tune, a filter that closes after each
note, and an echo. A tune is a row of bytes, one for each 48 ms: a note, a slide to a note, or nothing new. There are six (start, USB
recovery, installed, the goal of Steps, and something [goes into a socket](design.md#rings-from-a-socket) or comes out), and `SND_OWN`, for which a program gives the notes: the alarm does.

## Equalizer

`tone()` in `eq.c` changes a piece of a song in place. For each sample, in `float`:

1. Five filters one after the other: a shelf with its corner at 125 Hz, bells at 230, 910 and 3600 Hz, a shelf with its corner at
   6700 Hz. They work out only what they add to the sample, which is quicker, and exact where there is little to do.
2. A constant factor that makes up for the bands that were raised. It comes from the power of each band times how much that band has to
   do with how loud records are (`weight`). So Bass loses 3.5 dB, not the 7.5 its lowest band gained.
3. A limiter for the peaks that still do not fit into 16 bits. It looks 32 samples ahead, so it is there in time for a peak, and holds
   for 25 ms so that it does not follow a deep wave. Then it stays at the level that was needed lately, until there was no such peak for
   three seconds. So loud music keeps one level and does not pump.

**The curve goes through the handles.** Filters reach into the bands beside their own, so five filters set to the five values would give
another curve than the handles show. `share` says how much of each value every filter gets so that the sum is right.

**No clicks.** `change()` runs the old and the new filters side by side for one piece (26 ms) and goes over from one to the other. After
silence (a new song, winding) the sound rises within 3 ms. With Off nothing is calculated: the samples are those of the file.

**Low rates.** A band whose corner is above 0.4 of the rate is left out: at 16 kHz the highest one, at 8 kHz the two highest.

| Measured | |
|---|---|
| The curve against what `tone_shape()` says | within 0.07 dB at 44.1 kHz, 0.08 at 48, 0.31 at 32, 0.25 at 16 |
| Noise and distortion of a full tone, all sounds | −86 dB or less (a 16-bit tone itself has −94) |
| Clicks at a change, 132 pairs of sounds | at 1 kHz −92 dB, at 60 Hz and full level −66 dB (without the crossfade −28 to −38) |
| Loudness against Off, five kinds of made-up music and speech | 45 of 60 results within 1.5 dB, all from −4.8 (Voice with dance music) to +1.1 dB (Voice with speech) |
| Limiter, with the same | takes away 5.1 dB at most; its movements faster than once a second are 0.3 dB (rms) or less |

## Its numbers

`set.tone` is the number in `tone_name`, not the place on the screen, which is in `order`: so numbers that are kept stay valid when
sounds are added. `set.bands[5]` belongs to Own: four bits with a sign, −7 to 7 steps of 1.5 dB, 0 = flat.

To change a sound, change its line in `preset`. A new one gets a free number, 12 to 15: `[12] = T(...)` in `preset`, its name at the
end of `tone_name`, its place in `order`, and `NTONES`. Own keeps its number 11.

## Its screen

`toneapp.c` is a program (`app.h`), **Equalizer** in More. `aim()` works out the curve with the same `tone_shape()` that sets the
filters, at the rate of the song that plays, so the screen cannot show something else than is heard. The curve, the handles and the
spectrum (`np_bar`, the pitches of the visualizer) glide to where they belong by the time that has passed, not by pictures.

One picture has 87 rows, sent in strips of 20. While music plays, `app_sound()` gives the pitches, and how many milliseconds may be used
for each piece of sound; `tick()` draws as many strips as fit and goes on with the next piece. `prepare()` first makes tables for each
column (the line, its slope, the spectrum, the glow), and finds the first row that will look different: when only the music moves, two of
three pictures begin there. Drawing goes by columns; counted in an emulator that took 8.4 to 9.4 ms a picture when it had six rows more,
half of what it took by rows.

Light is added to what is there, as a glow should be on a dark screen. If the colors are the listener's own, dark on light (`paper`), it
colors the page instead.

`tone_off` is for comparing. It is not saved, and ends with the program, with any change of the sound, and when a song is asked for in
another way.

**Ways in and out** (`shell/programs.c`): `app_row` remembers the screen whose row opened the program, and what lay below that one. `row_end()` goes
back there; if the song has ended meanwhile, its menu is gone, and it goes to what lay below: the list or Home. The program takes the
memory of Music's lists, so the folder is read again afterwards (`folder_again()`), from the top if its card has gone.

## Volume limit

`set.limit` is 0 to 3, for `limits` in `shell/loudness.c`. `apply_volume()` lowers `set.vol` and `vol` to it, so it also holds at the start.

Headphones with their own volume report it whenever it changes. `bt_limit()` looks at it in each turn of the main loop, and asks them to
go down if it is too much. Those with only a few steps answer with the next one they have, which may be above again: if that comes within
300 ms, nobody has pressed anything, and the player asks for one step less from then on (`coarse`, at most 5, until the connection ends).
It gives up after six tries with the same answer.

## Memory and time

| | |
|---|---|
| The program | 5,292 bytes of code and tables, 2,548 of variables, 560 of stack |
| Always in memory for the sound | `eq.c`: 3,240 bytes, most of them in the second part of the system, as they only run when something changes |
| Stack of `tone()` | 10,264 bytes at a change, which is why `TONE_STACK` is 10,600. The decoder is not on the stack then |
| Time | about 7 % of the processor for 44.1 kHz stereo: 6.6 million cycles a second, counted in an emulator with the times of each kind of instruction. With Off none |

Pictures a second while an MP3 plays, in the simulator with times worked out for the player: 40 when only the music moves, 23 to 25 when
the curve does as well.

## Known limits

- Songs with 8 kHz come in pieces of 144 ms, and there is a little drawing for each: the picture is slow there.
- The start-up sound always has the level of volume 16, or 15 with that limit, whatever the volume of the music is. Its own samples are
  quieter than those of a loud song.
- The limit is there for the ears. In headphones an alarm stays below it (`in_limit()`), from the loudspeaker it is as loud as was chosen.

## Tests

| `tools/test.sh` | |
|---|---|
| `tone` | the program, its rows and the limit in the simulator: every way in and out, every key, that the sound chosen is the one heard, what is kept, headphones of all kinds, every style, no gaps, random keys and events. `sim/tone_test.py keys limit` runs only some |
| `host` | `os/host/tone_test.c` runs the real `eq.c`: response, distortion, level, clicks, Off bit for bit, all rates, mono and stereo |
| `menu` | all twelve sounds from the row of a song, heard at once |
| `kept` | the settings, also those of an older version |

For these the simulator has `BTSTEPS=N` for headphones with N steps of their own (0: they ignore what they are told), `expect:own=N` and
`btvol:N` for their volume from 0 to 127, and `sent:Y`, which says how often row Y was sent to the screen. `DRAW=1900 DECODE=8600` are the
microseconds for a strip of this program and a piece of MP3 as worked out for the player; the usual ones are longer.

Not tried on a real player yet: go through all sounds with a song one knows well, on wired and on Bluetooth headphones; look whether the
curve moves smoothly while an MP3 plays; set the limit to 15 and turn the headphones up on themselves.
