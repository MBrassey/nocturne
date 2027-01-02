# Speed, repeating a part, and places in long recordings

- [Where it sits](#where-it-sits) · [How the pitch stays](#how-the-pitch-stays-tempoc) · [What is too fast](#what-is-too-fast)
- [A part over and over](#a-part-over-and-over) · [The places](#the-places) · [When something is saved](#when-something-is-saved)
- [Memory](#memory) · [Tests](#tests)
- What the listener sees: [faster and slower](../MANUAL.md#faster-and-slower), [a part](../MANUAL.md#repeat-a-part),
  [long recordings](../MANUAL.md#long-recordings-go-on-where-you-stopped). How a file becomes sound: [Songs](decoders.md)

## Where it sits

`player.c` calls `piece()` for the next 1152 samples of the queue. At 1x that is `decode()` straight into a buffer of the queue, and nothing
else. At any other speed (`set.speed`, see `player.h`) the decoder writes right behind the last samples of the song, where `tempo.c` looks
at them: `tempo_begin()` gives it that place, `tempo_feed()` says how many samples have come, and `tempo_piece()` makes the pieces. When a
song was once at another speed, that stays so until its end or until it is wound: at 1x the samples then pass through `tempo.c` unchanged.
The equalizer and the bell of a goal that was reached come last, so they cost the same at every speed and sound as they should. Songs follow
each other without a sample too few or too many: the last ones of a song wait in `tempo.c`, and the first ones of the next come right behind
them. Only if none follows, or not in time, they come out as they are.

The place for that is not a new one. The six buffers of the queue take turns; at another speed the last one leaves (`few`, `turn()`), as
soon as its turn comes and it is free. `song_wide` lies right behind it, and nobody else needs it, but for two decoders. The other five are
enough for a queue as long as before, if a piece is only begun when there is room for it: `audio_queue(0, 0)` waits for that. Vorbis and WMA
have their tables in `song_wide`; there the last two buffers leave, and one piece less may wait (`audio_most`): 72 ms of sound instead of
96. **A new decoder that wants `song_wide` for itself has to be named beside these two in `begins()` (player.c).**

The clock and the place in the file follow what was decoded, as ever; so both are right at any speed, and winding, going on later and the
end of the song need nothing new. What is heard is up to 43 ms beside that.

## How the pitch stays (`tempo.c`)

Overlap and add, by similarity (WSOLA). A piece of 24 ms is made of two halves: 6 ms of the song as they are, then 6 ms in which it fades
over to another place. That place is looked for within 15 ms around the one where the song should be by now: the one whose next 6 ms are
most like those that would have followed. So a wave of a voice is followed by the next one, and nothing sounds hollow or doubled. How far
the place was off is made up for the next time; the speed is exact in the long run.

- Two short jumps instead of a long one keep drums: at 2x each beat is still there. Searching wide enough for one period of the lowest voice
  (80 Hz) keeps the pitch.
- Both channels are compared, and move together.
- The search tries every third place first and then all around the best, compares only every 19th number, left and right in turn, and stops
  adding up where a place is worse than the best so far.
- A rate change inside a file, a new song, or winding: it forgets what was before (`tempo_begin()`).

## What is too fast

Two sums tell what the last pieces of the song have cost. `took` is the time in `piece()`, multiplied by the speed that the processor had;
`waited` is the time for reading the file in `fill_in()`, less what was decoded meanwhile. `player_can()` tells from them whether a speed
leaves enough for the screen and the buttons: 10 % of the time if `tempo.c` runs already, 16 % if that still has to come on top. What plays
already may go on with 6 %, so it does not go to and fro. Two steps down have to leave 14 %, three 18: `tempo.c` takes as long for a second
of sound at any speed, so with a slower one each sample of the song costs more than was measured. It counts with the speed that [the
processor will have](../DEVELOPING.md#the-speed-of-the-processor): that is 192 MHz only if the decoder alone needs more than three quarters
of 144, however slow the card is.

`set_speed()` in `shell/playing.c` asks when a speed is chosen, and about 40 times a second while a song plays: if the next one needs more, or the
card becomes slower, the speed goes down. The last 64 pieces count: the decoder's work as soon as there are 6, so that a song that is too
much gets the speed that it can have while the first pieces still wait in the queue; reading once there are 32, and one read for 20 ms at
most. When a card makes a pause now and then, that may be heard, but the song goes on as fast as before.

`player_fill()` waits until the queue is full; for a song that needs more than the whole processor that never happens. It gives up after
300 ms, so that the buttons and the next song stay in reach, and at once when the speed is too high: then nothing is in the way of a lower
one.

| Time for 100 ms of sound, stereo | 0.75x | 1.25x | 1.5x | 1.75x | 2x |
|---|---|---|---|---|---|
| `tempo.c`, 44.1 or 48 kHz | 3.0 ms | 4.4 ms | 6.7 ms | 9.0 ms | 10.4 ms |
| `tempo.c`, 22.05 kHz | 1.8 ms | 2.3 ms | 4.5 ms | 5.1 ms | 6.3 ms |

These are instructions counted in QEMU, at two cycles each and 96 MHz, for noise: that takes the longest to compare. The decoder comes on
top, at 2x twice, and the equalizer once, with 10 ms at any speed. Together, as a share of the processor at 96 MHz (it can do 200 %, and gets
faster from 70 % on):

| Stereo, with the equalizer, without reading the file | 1x | 1.25x | 1.5x | 1.75x | 2x |
|---|---|---|---|---|---|
| MP3, 320 kbit/s, 48 kHz | 37 % | 48 % | 57 % | 66 % | 73 % |
| FLAC, 96 kHz, 24 bits, loud noise | 66 %; 57 % measured with music | 84 % | 100 % | 116 % | 131 % |
| Monkey's Audio at Extra High, 48 kHz, 16 bits | 84 to 89 % | 107 to 113 % | 128 to 135 % | 149 to 157 % | refused: 168 to 178 %, and the file has to be read |
| the same at 96 kHz | about 174 % | refused | refused | refused | refused |

Reading comes on top: 14 % of the time for that FLAC at 2x, if the card takes a millisecond for each command. So all songs reach 2x but FLAC
above 48 kHz, for which the card decides between 1.75x and 2x, and Monkey's Audio. At Extra High that gets 1.75x with 16 bits, some songs
from a CD 2x, and 1.5x with 24 bits or a slow card; above 48 kHz it is 1.5x at Normal and High and 1x at Extra High. With a processor that
stays at 96 MHz, as it does after it has stopped at more, FLAC with 96 kHz plays at 1x.

## A part over and over

`part` in `shell/playing.c` is 1 once the beginning is chosen, 2 with the end. The beginning is `player_resume_secs` and `player_resume_pos`, where
the player begins a song. What counts is the moment in which **M** was pressed, not the one in which the row was chosen: `np_wake()` notes
it (`m_secs`, `m_pos`). Whoever has wound back to before the beginning, chooses a new beginning. At the end it winds back to exactly that
place. A part that reaches to the end of the song simply plays the song again from there. Beginning and end are in `clip` (`clip.h`), too:
[the page that saves the part](voice.md#what-it-is-opened-with) is opened with that.

## The places

`places.c`: `place_recall()` is asked when a song is opened, and looks into the file, unless something else has said where it is to begin:
`player_resume_pos`, with `FROM_START` for a song that only follows. `place_note()` is told every second where the song is. In memory are
only the last four recordings (`latest`). `places_save()` puts them in front of those that the file has. So nothing is lost when saving has
to wait for some songs. An entry has 8 bytes:

| Bits | |
|---|---|
| 28 | sum of the file's name, its size and its storage (`song_key()`) |
| 4 | speed |
| 18 | seconds; 0 = from the beginning |
| 14 | place in the file, in steps of its size / 16384. Kinds of files that find any second exactly don't need it |

The file `/A02OS.PLC` ([in the player](storage.md#what-the-player-remembers), on a card only if that can never be written) has 63 entries, the latest first, four
bytes of zero and a sum over the entries: 512 bytes, twice. The two are written one after the other, so losing power spoils one of them at
most. Anything with a wrong sum is ignored; with a right one any contents do no harm. It is read anew before it is written: it may be
another card by now, with entries of its own. If neither half can be read, as with a bad contact, nothing is written: nobody knows what that
would destroy. With no place to write, the last four are known until the player is switched off, and the song that played last is in the
clock's registers.

`set.pos` and `set.secs` are taken together when a second begins, so the clock does not wander off however often a recording goes on.

## When something is saved

The settings, and the places with them, used to be saved before every song. In the built-in storage that takes 30 to 250 ms, a hole in every
mix. For a song that somebody has chosen it is still so: it is silent then anyway, and what was heard before is safe at once. One that only
follows, or begins again by itself, is saved ten seconds later (`save_t`), with sound in advance. That is put off once (`soon`): with songs
shorter than ten seconds it happens when the next one ends. After that every five minutes. As before, this leaves out songs that begin less
than ten seconds after the last time, or after switching on.

`save_later()` puts that off while a song plays that needs more than 100 KB of its file a second. `player_needs()` counts that: at another
speed it says twice as much, and three times for Vorbis and WMA, as less of these is ready in the queue then. What had to wait (`put_off`)
is saved before the next song, whatever that is. And when `nand_due()` says that the built-in storage has [much to put in
order](storage.md) first, it waits until nobody listens (`store_tick()`) or the player is switched off.

While the built-in storage writes a page there is no room on the stack for a decoder; so `diskio.c` lets the sound catch up after each one.
With 20 ms for every page no kind of song skips, not even the first time, when the files are made; with 30 ms only FLAC with 96 kHz and
Monkey's Audio at Extra High do.

## Memory

| | |
|---|---|
| Code and constants | 2,748 bytes that are always there, 1,260 of them `tempo.c` and `places.c`, at the beginning of the [fourth part of the system](../DEVELOPING.md#memory), and about 400 for the repeated part |
| Variables | 104 bytes, 32 of them the last four places |
| Stack | 64 bytes for `tempo_piece()`, 624 for `places_save()`. The deepest way to a write takes 18,464 of the 24 KB, with the page of the flash; below that `nand.c` asks for 2,000, and has 6,112 |

The options for `places.o`, `player.o` (`os/smaller.mk`) and `tempo.o` only make them smaller. They were measured: `tempo.c` is as fast with
them, `player_levels()` 1 % slower, and the results are the same, bit by bit.

## Tests

`tools/test.sh tempo places`, or `sim/tempo_test.py` and `sim/places_test.py` with parts of the names of their checks; both use
`sim/device.py`, a player with its storages and what it keeps while it is off. `OWN=1 sim/tempo_test.py` has the songs in the built-in
storage and no card.

- `tempo_test.py` lets the real player code turn files into sound (`sim/fuzz`, `SPEED=` one digit for each stretch of the song) and looks at
  that: tones at eleven rates, every sample's place in the song, drums, silence and full scale, songs of 1 to 5000 samples, a comparison
  with ffmpeg's `atempo`. Then the whole player: the clock, songs one after the other, parts in every kind of file, the most demanding
  songs, slow cards, random keys.
- `places_test.py` runs `places.c` alone against plain lists (`sim/places_fuzz.c`: random songs, failures, power losses, cards and files),
  then the whole player: all rules above, the sound at the place, the power gone after every sector written, cards that fail or change.
  While the places are written to the card from which the song comes (FAT16, FAT32, exFAT, clusters of 512 bytes and 32 KB, the songs'
  clusters in disorder), every sample is right, and so are the songs and the file system afterwards.

In the simulator `STRETCH=` is what a piece at another speed costs, `NANDWRITE=` a quarter of what a page of the built-in storage takes,
`DUE=` and `DUE_AT=` let one of these take longer, and `GAPLOG=1` also tells how long it was silent between two songs.

On a real player, once: an MP3 with 320 kbit/s at 2x plays for a minute without a click while folders with covers are opened; the voice of
an audiobook at 1.5x and 0.75x sounds natural on headphones; a FLAC with 96 kHz plays without a gap at 1.75x or 2x, whichever it says, and
one of Monkey's Audio with 48 kHz at Extra High says **This song: no faster** before 2x.

With a cable, from the computer (`tools/player.py`; the song of the first check is on the screen):

    tools/player.py key volup voldn m 1 down down down down down 1 play 1 play 1 play 1 play 1 back     # Speed: 2x
    tools/player.py state; sleep 10; tools/player.py state     # secs: 20 more, underruns: no more
    tools/player.py load 10     # what the processor has to do meanwhile
    tools/player.py key volup voldn m 1 down down down down down down 1 play 10 m 1 play     # a part of it, over and over
    tools/player.py key m 1 play     # not any more

At 192 MHz the player is not to be seen from the computer: with FLAC above 48 kHz and Monkey's Audio only its own screen tells, and
`tools/player.py report` afterwards.
