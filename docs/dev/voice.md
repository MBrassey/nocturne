# Voices and clips

- **The page:** [What it is opened with](#what-it-is-opened-with) · [Round and round](#round-and-round) ·
  [Another voice at once](#another-voice-at-once) · [How it is saved](#how-it-is-saved) · [What can come in between](#what-can-come-in-between) ·
  [The picture](#the-picture)
- **The voices:** [Throat and mouth](#throat-and-mouth) · [The ten](#the-ten) · [Echo and Hall](#echo-and-hall) · [Room and time](#room-and-time) ·
  [How good they are](#how-good-they-are)
- [Tests](#tests)
- What it does: [the manual](../MANUAL.md#another-voice)

A recording in another voice, or a part of a song: it is heard round and round, and **Play** keeps it as a recording of its own. What it
comes from is never written to. `clipapp.c` is the page, `voice.c` and `room.c` are the voices, `clip_signs.h` is the picture.

## What it is opened with

`clip.h` has all of it: a voice, and from where to where. The file is the highlighted recording (`file_dir`, `file_name`), or the song that
plays (`play_dir`, `play_name`) if there is an end. For a song `part_step()` fills that in when the part is chosen, as the player itself needs
the end of it.

| | Opened by | Begins with |
|---|---|---|
| a recording, all of it | **Change voice** in its menu (`memos.c`) | Deep, or the voice of the last time |
| a part of a song or a memo | **Save this part** in the menu of a song while a part of it repeats | Original |

So a part is saved by one press of **Play**, and a recording is heard in another voice at once. With the original one, a whole recording is
not saved a second time: **Choose a voice first**.

**Back** leads to where it was opened (`leave()`). A song goes on, from where the part begins, and that no longer repeats. In the list of
recordings the new one is in the light. A memo that was chosen in the Recorder or in Files had that program below it, and there is only room
for one. So if a part of it was saved, the list of the Recorder comes instead of the memo (`was_listed()`).

## Round and round

- **The same decoders as in the player.** `player.c` gives three functions for that, `song_begins()`, `song_reads()` and `song_decodes()`.
  So there is no kind of file that plays but cannot be cut.
- **First the answer, then the sound.** A press only says that something is to begin (`starts`), and the page is drawn. Then `tick()` opens the
  song and goes on towards its first sample, 60 ms at a time, with a look at the buttons in between (`first_sound()`). An APE song may have
  to decode a second and a half for that, and in an [Ogg file](ogg.md) with a hundred songs all before the right one are opened, which takes
  seconds. Saving begins in the same way.
- **It is what was heard.** A part begins where the player itself begins when it repeats it (`find()` in `codec.h`), and has as many samples
  as its seconds say. With WAV, Vorbis, WMA and APE that is the first sample of that second. With FLAC and M4A it is the beginning of the
  block with that sample, less than a tenth of a second earlier. MP3, MP2 and AAC only know a place in the file: that is where the menu was
  opened for **Repeat part**.
- **No seam.** When it begins again, what is missing between the last sample and the first one goes away within 10 ms (`join()`). A
  recording takes a breath of half a second before, a part does not: music goes on in time. Only APE may need up to a second and a half to
  get to the first sample; then there is silence until it is there (`fill_buffer()`), and no stutter.
- **The end comes early enough.** Where a part is about to end, more of it waits in the queue, because then the file has to be read at another
  place, and a picture may be in between (`enough()`).
- **No piece is too short.** One that is over before anybody looks after the queue again is heard twice, and a strip of a picture takes 6.4 ms.
  So where a part ends with a few samples only, the last two pieces share what there is. Where a file ends, the silence behind it begins in the
  same piece (`LEAST`, `fill_buffer()`).

## Another voice at once

`pump()` keeps only an 18th of a second in the queue, in pieces of 28 ms at the most, instead of everything that has room. So **M** and
**VOL** are heard after 50 to 75 ms. The old voice fades out within 5 ms. The new one knows nothing of what was said before, and so its first
sample comes after up to 39 ms (`voice_late()`), faded in as well. That is shorter than the pause between two syllables, and nothing clicks.

The sound goes through the voice first and through the equalizer after that. What is saved has the voice, but not the equalizer: that
belongs to the headphones.

## How it is saved

As a WAV file with 16 bits, in the folder `REC`, at the rate of what it comes from, in one channel. Echo and Hall have two, and so has a
part of a song that is in stereo and stays as it was. It is WAV because the encoder for [MP3](mp3enc.md) would need the place in which the
decoder is.

- **Its name** is that of the recording or song, and that of the voice in the language of the player: `Memo 12 Robot.WAV`, `Paper Boats
  clip.WAV`. If there is one already, a number follows.
- **Whole or not at all.** It gets its name when it begins, but is hidden from the first write on (`f_draft()`: hidden, and of the system),
  until the last byte and the right size in its head are on the storage. Only then does one single write make it visible (`f_show()`). So
  whatever happens in between, there is either all of it or nothing, in the list, in Music, and on a computer.
- **What a cut leaves** only takes up room. The next time the page is opened, `tidy()` removes it. It knows its own drafts by a mark behind
  the head (`JUNK`, `clip`), or by having no bytes at all, and touches no other hidden files.
- **Where to** is up to `place.h`, as for every recording: where the Recorder puts them, and if that has no room, is locked or fails, the
  other storage. If nothing takes it, the page says why, all sounds on, and nothing is left behind. A WAV file cannot have more than 4 GB,
  which are twelve hours of a memo with an echo: **Too long**.
- **It takes** about a quarter of its length, and half of it for the radio in stereo: as long as the processor needs at 192 MHz. **Back** stops
  it.

## What can come in between

| | |
|---|---|
| Card pulled out | **Card removed**, and the list, or Music with what there is now. If it was being saved: what was written is a draft |
| A transfer fails | each is tried again (`song_reads()`, `diskio.c`) |
| An alarm | it comes first, and closes the page. Afterwards the page is opened again with what `clip.h` has. If it was being saved (`CLIP_SAVES`), that is done anew from its beginning; else it waits silently for **Play** |
| Headphones pulled out, Bluetooth lost | silence until **Play**, whatever else is pressed. What is being saved is saved |
| A computer asks for the storages | the page closes, and they are its own. What had only just begun to be saved is given up. A moment later the processor runs at 192 MHz, and a computer does not see the player (`speed.c`): then the recording is whole first, and the drives come 10 s after it |
| Three minutes without a button | silence, and the light may go out |
| The power menu | silence; the page goes on behind it. Switched off while it saves: as if the power had gone |

## The picture

A ball of 200 points of light takes another shape for each voice, and shivers with the sound (`gather()`, `listen()`). While it saves, as
many points are lit as there is done of it. That needs no words and no number, and the same points are then the whole ball again. There is a
picture every 33 ms, but never when fewer than two pieces of sound are in the queue. It takes 4 ms to work out at 192 MHz, and 2 to send.

## Throat and mouth

A voice is a buzz from the folds in the throat, and the mouth gives it its shape: the shape is the word, and the speed of the buzz is the
pitch. A tape that runs slowly lowers both, and sounds like a tape. So `voice.c` takes them apart, changes each by itself, and puts them
together again, a hundred times a second:

1. **The mouth is measured** in the 30 ms around the moment, by linear prediction: as a row of 16 to 32 tubes, one after the other, of
   different width (`measure()`, `tubes()`). What is left when this shape is taken away is the buzz (`without()`).
2. **Another mouth.** One that is smaller by a fifth has all its tones a fifth higher. That is the same as to ask how alike the sound is to
   itself after a time that is longer by a fifth. So that is what is asked, and no tone of the mouth has to be looked for, and none can be
   mixed up with its neighbor.
3. **Another pitch.** The buzz is read more slowly or faster. Who reads at another speed falls behind or runs out of it. Then it goes on a
   turn of the folds earlier or later, where the sound is most like it (`a_turn()`), and fades over within 5 ms. Read slowly, the buzz has
   no high tones any more: those are added from the buzz as it was.
4. **Together again.** The new buzz goes through the new mouth (`with()`). Between two measurements the widths of the tubes change step by
   step: there is always a mouth between two mouths, but not always one between two filters.
5. **As loud as before** over a fifth of a second (`as_loud()`).

**Nothing is too loud.** A song is as loud as a sample can be. Whatever is done to it, some of its moments need more than that then. So all of
it gets less loud at that moment, and comes back over half a second (`held()`): with Echo and Hall, too, and for both ears alike, or the sound
would move from one to the other. Nothing is cut off or bent, which would be rough. A memo has room enough, and keeps every sample.

It is as exact as it can be with numbers of 32 bits, and a computer gets the same samples as the player, to the last bit
(`-ffp-contract=off`). How the sound is cut into pieces changes nothing, either.

Above 24,000 samples a second, all this works at half the rate: a voice has nothing above 11 kHz that somebody would miss. What is in stereo
is mixed.

## The ten

| | Pitch | Mouth | |
|---|---|---|---|
| **Original** | | | not one bit is changed |
| **Deep** | 0.72 | 1.14 times as large | a larger person |
| **High** | 1.5 | a sixth smaller | a child |
| **Giant** | 0.55 | a third larger | nobody is that large |
| **Robot** | always 110 Hz | the same | a buzz of its own. With half a beat between two it sounds hollow. What is air, as in *s* and *f*, stays air |
| **Whisper** | none | a little smaller | only air, with less bass where there was a voice |
| **Alien** | | | each tone becomes two, 38 to 66 Hz higher and lower |
| **Telephone** | | | 300 to 3,400 Hz |
| **Echo** | | | four times a second, from left and right in turn |
| **Hall** | | | a large room, for a second |

## Echo and Hall

`room.c` has nearly half a second of memory, at 12,000 samples a second: that is why high tones are missing in it, as in every large room.
What is heard directly is not touched, it only makes room for the rest. The echo has the memory as one line with two places to read from. For the hall it is twelve pieces
that lead into each other, a plate of steel that rings, after J. Dattorro, *Effect Design* (1997). Two of them change their length all the
time by a few samples, so that no tone of its own rings.

Both go on for a while when the recording is over (`voice_rings()`), also in what is saved.

## Room and time

| | |
|---|---|
| The page | 10,508 of 10,752 bytes (`clipapp.c`, its constants, and what only it needs of `fs.c` and `player.c`), its variables in the place of every program |
| The voices | 9,100 of 9,216 bytes (`NOCVOICECOD`), at the beginning of `shared_buf`. What is heard has five places of 4,608 bytes behind them, in `more_buf` and, if the decoder does not need it, `song_wide` |
| Always there | 48 bytes: the row in the menu of a song, the way to the page, and with what a new file is marked |
| Stack | 5,900 bytes at the most; a decoder needs more |

How fast the processor has to run for a voice alone, counted in an emulator with what the processor's manual says each instruction takes.
First on average, then for the piece that takes longest:

| | 24,000 a second (a memo) | 48,000, stereo (the radio) |
|---|---|---|
| **Deep** | 38 and 43 MHz | 45 and 63 |
| **High** | 39 and 43 | 46 and 60 |
| **Giant** | 39 and 46 | 46 and 66 |
| **Robot** | 30 and 31 | 37 and 46 |
| **Whisper** | 28 and 29 | 35 and 43 |
| **Alien** | 4 and 4 | 11 and 13 |
| **Telephone** | 6 and 6 | 13 and 15 |
| **Echo** | 8 and 8 | 20 and 21 |
| **Hall** | 27 and 29 | 40 and 41 |

The page runs at 192 MHz. With a recording of the radio (MP3, about [30 MHz](decoders.md#speed)) the worst piece takes half of the time. The
most that can come together, Giant and an APE song at Extra High, needs two thirds of it on average; then there are fewer pictures, but the
sound goes on.

## How good they are

A made-up speaker says words of which the pitch and the mouth are known at each moment. So it is known, too, how a larger or smaller person
would say the same. Against that the voices are measured:

| | |
|---|---|
| Pitch of Deep, High and Giant | right within 5 % in 93 to 99 % of all moments. That of the speaker as it was is found in 95 to 98 % |
| Mouth of these three | 2.0 to 4.4 dB away from the right one, between 100 and 10,000 Hz |
| Robot | 110 Hz in 98 % of the moments, whoever speaks |
| Whisper | no pitch is left. An *s* is as loud as before, within 0.2 dB |
| Telephone | 24 dB less at 150 Hz, 25 dB at 5,000 |
| Echo, Hall | 40 dB quieter after 1.4 s and 0.95 s, and silent after two |
| How loud | within 0.6 dB of what it was; Echo and Hall 1 dB less, as their pauses are not silent any more |
| A song as loud as it can be | 2 to 3 dB less loud, Whisper 5 and Robot 7. What is rough in it is 27 to 42 dB fainter than the sound, where it was 12 to 28 before there was `held()` |
| Other rates, 16,000 to 48,000 a second | the same |
| From voice to voice | nothing above the highest tone that is there anyway: no click |
| How late | 0 to 39 ms. In what is saved that is taken away: it begins and ends where the recording does |

What they cannot do:

- **Two people at once** have two pitches, and there is one buzz. They sound hoarse. So does music, but for single instruments.
- **Loud noise** becomes a part of the buzz. For Robot and Whisper it is air. [The noise filter](quiet.md) helps, but only while it is
  recorded.

## Tests

- `voice` in `tools/test.sh` (`sim/voice_test.py`) measures all of the above. `os/host/voice_test` and `make arm-voice` in `os/` compare the
  computer's samples with those of an emulated Cortex-M4, and look for numbers that are none, with silence, a single pulse, and the loudest
  sound there is.
- `voices` (`sim/voices_test.py`) is for the page, in the simulator:
  - What is heard and what is saved are the same samples, and those are what the voices make of the recording. From 13 kinds of songs a part
    has the samples that the song has there, and each round has as many as its seconds say.
  - **The power is lost after every single write,** on FAT16, FAT32, exFAT and the player's own storage. Then there is all of it or nothing.
    The page is opened again after some of them, and nothing may be left behind.
  - The sign of each voice: alike on both sides, as clear on paper as on a dark page, and its ring closes without a dent (`the_signs`).
  - No room, no room in the middle, more than 4 GB, a locked card, one that fails or is pulled out at any write, damaged files.
  - An alarm, headphones that are pulled out, Bluetooth that is lost, the power menu, three minutes without a button: while it is heard, and
    while it is saved. Next on the headphones in the menu of the song: the row of the part goes, and what was in the light stays there.
  - 90 presses in a row are each answered within 80 ms, and the sound has no gap. So are ten while the part is still looked for, behind 110
    songs in one file. Three hundred buttons at random, with all that can happen meanwhile.
