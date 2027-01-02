# FM radio

- [Search](#search) · [Names and texts](#names-and-texts) · [The list](#the-list) · [Its picture](#its-picture) · [Recording](#recording) ·
  [Memory and time](#memory-and-time) · [Tests](#tests) · [On a real player](#on-a-real-player)

An RDA5807 on two wires, which it shares with the [motion sensor](steps.md#the-sensor). Its sound comes in through the sound input, whose
DMA writes it into a ring; the output's DMA plays the ring half a turn later. Both run from the same clock, so they stay half a turn
apart, and the processor only draws.

| | |
|---|---|
| `radio.c` | the chip's registers, search, names and texts, the stations in memory |
| `radio_hw.c` | what the chip is told and asked over the two wires (`wires.c`), and the way of the sound |
| `tapes.c` | recordings, which go on when the program below is closed, and what they are called |
| `radioapp.c` | the screens, and the list's file: a program (`app.h`), read when it is opened. What draws the screens are three parts of it that [take turns](#memory-and-time) |
| `dial.c` | the picture on its own screen, which lies in the same part as that |
| `air.h` | what the program has from the shell |
| `os/host/rda5807.h` | a model of the chip, for the host tests and the simulator |

The first three are one part of the system that is [read when it is needed](../DEVELOPING.md#parts-read-when-needed): `player_radio()` puts
it into the place of the decoders when the radio is switched on, and there it stays until the next song, film or memo. Only its variables
are always in memory, and `regions[]`, which the settings need, too. If it cannot be read, the radio does not open and says so. Before
`player_radio()` and after `air_close()` nothing of it may be called: `radio_state` is `RADIO_OFF` then. Only `chip_off_start()` is apart,
with a copy of all it needs: a restart leaves the chip on, and the start switches it off.

## Search

The player tunes to one channel after the other, as the original system does, and looks at the chip's sign for a station and at
the strength.

- After tuning, the sign can be trusted after 40 ms, the strength after 120. A channel with nothing is left after 40, however long the
  pictures take that are drawn meanwhile: if the next look came later, the player waits for it, for less than 20 ms.
- A strong station is seen 100 kHz beside its place, too, and weaker at 200 kHz. So the strongest place in a row counts, and
  what is found right beside the station where a search began has to be clearly stronger than that.
- 96.0 MHz is four times the player's own clock of 24 MHz: without any antenna it looks like a station with a strength of 14. A
  real one has to have 22 there.
- `radio_keen` says how thorough a search is. 0, from station to station: one look at each channel. 1, the first round of "Find
  stations": two looks, four where something is heard. 2: four and six, and the chip's threshold is 6 instead of 8. That round
  follows by itself when there were three stations or fewer, or when a search found nothing, if headphones are in.
- The registers have the values that were measured on a player. Only two bits follow the area: the treble (50 µs in Europe and
  Japan, 75 µs in America and as long as the area is not known) and the band's lower end in Japan. The chip always counts steps
  of 100 kHz: with 200 it would begin at 87.0 and miss America's odd tenths.

- A search that is broken off, by a pause, the power menu or headphones that are pulled out, returns to the station it began on:
  where it had got to there is only noise.

A chip that gives no answer nine times in a row, or is never ready, has lost its settings. It is started again and returns to
its station.

## Names and texts

The chip reports damage in the first two words of a group, and says nothing about the other two, which carry the letters. Groups
with more than two wrong bits in the first two are left out, and a letter counts once it came twice in a row; one of a text at
once, to be corrected later. A name is shown when all four pieces came since it was last different, so there is never a mixture
of two, as many stations send several in turn. The list keeps its name for good, so there another round without a change is
needed.

## The list

`stations[]` has 10 bytes for each: frequency, strength when it was found, star, name. It stays in memory while the player is
on.

`Radio.txt` holds the text twice, at 0 and at 2048, each filled up with spaces to 2048 bytes. The letter in the title line is
the same as the last one of that copy, and another one after each save. A save writes over the second copy and then over the
first, so one of them is whole at any moment. A copy with two different letters is not used. Where neither is whole, the file
comes from a computer: then it is read up to a second title line, in nearly any form. A save takes four writes, 40 to 160 ms;
making a new file and deleting the old one would take eighteen. If the storage has no room for the second copy, the file gets its
old length back: otherwise a list deleted long ago, which lay in that place, could turn up in it.

It is saved at once after a choice; a name that was learned meanwhile after 30 seconds at the earliest, and only if the storage
does not have to be put in order first (`nand_due()`). A file that could not be read is not written over.

While something is recorded, the recording has the storage for itself: on a card that takes 30 ms for a sector the list needs 0.8
seconds, and a button would have to wait for all of that. So a name that was learned waits until the recording has ended, and a choice
until no button has been pressed for three seconds. When the screen is left, or the player goes off, both are saved at once. In the dark
no program does anything: what is left then is saved after the next button. If the power goes before that, or the card is pulled out, the
file is as it was, and the name is learned again later.

## Its picture

`dial.c` shows the band as a floor that runs into the depth, with a line for every half megahertz between the ends of the region. 11 pixels
are a megahertz on the horizon, and 63 at the lower edge of the display. One stands in the middle of it, on a beam that is as bright as the
station is strong. The stations of the list are posts on the horizon, in four heights as their strength. Between the words and the horizon are
no more than 15 empty rows, as there are always two lines: a station that sends nothing has "Radio" and how well it is received.

- **It moves with the hand:** `stand` is the place in the band that is shown, and runs after `radio_khz`: in 24 ms it takes three eighths of the
  way that is left. A search looks at another channel every 40 ms, so the floor runs by evenly.
- **It moves with the sound:** `hear()` makes the line on the horizon of the piece that is heard at this moment. The line begins where the sound
  rises through zero, so a tone stands still, and it is as high for a soft station as for a loud one.
- All of it is drawn from `stand`, `wave` and `shown` (the figures) alone. So a picture that is made in several strips fits together, the test `redraw` can compare
  every pixel, and in a pause nothing has to be drawn at all.
- 32 rows change with the sound, 4.1 ms of 24. While the floor runs it is 71 rows and 7.7 ms. The figures of the frequency take 11 ms, as each
  pixel is measured from the strokes of the pen (`figures.h`). So during a search they show every other channel, 12 times a second, or the
  search would take a fifth longer. The name and the text below them only come when it has found something.

## Recording

`take()` runs wherever the player waits (`feed_also` in `feed.c`). It gives what has come into the ring to [the encoder](mp3enc.md), 12 ms
at a time and at most three of these at once, and puts what that makes into 31 parts of 1 KB. They lie in memory that only a song needs:
what is read ahead, and what the encoder leaves of the decoder's data. The encoder itself lies behind the radio in the decoder's place.
`pump()` writes the parts, 8 KB at a time, whenever `player_fill()` is called (`fill_also` in `player.h`): from the main loop, and during
any work. With 192 kbit/s that bridges 1.3 seconds, more than a slow card needs for a write. The [quality](recorder.md#how-it-is-recorded)
is that of the Recorder. A card that takes long for that gets 4 KB at a time, if they are quicker (`portion.h`), and as long as there is
room, the main loop has a moment after each look at the buttons (`keys_t`) to draw what they ask for. With more than about 12 ms for each
sector a card is too slow: the screen says so [as in the Recorder](recorder.md#from-the-microphone-to-the-file), at once and at the end.
Also then, up to 30 ms for a sector, a button is answered within half a second. So is the one that ends the recording, with "Saving...";
after that nothing else happens until all that waits is written, at most 80 sectors. A short press in that time is not lost (`glance.h`): it
comes afterwards.
[Without a card](recorder.md#into-the-players-own-storage), 16 KB of this memory are lent to the player's own storage, and 12 parts bridge
half a second. The sound itself does not pass through the processor and is not touched.

The file begins with [a header of 16 KB](mp3enc.md#a-file-of-the-player), so everything is written in whole sectors and pages. Until the end
is known it does not say how long the recording is, and the length in the folder is saved every 5.5 seconds, in the player's own storage
less and less often: that way a recording can be played after a power cut, too. It ends by itself just below 4 GB, after two days.

While a card is started again after a bad contact, the recording waits for it: `card_in()` says so to the disk layer
before it begins.

**The question before it ends:** `ask_tape()` in `shell/question.c` returns 1 when it has put it on the screen. It stands at the beginning of
`play_request()`, `play_from()` and `app_alone()`, and before Play on the radio's own screen: every button that takes the sound away from
the radio leads through one of these. After a yes, Play is pressed once more (`key_inject`) in the row where it was asked, so nobody has to
remember what was wanted. `app_alone()` returns 0 while it is asked; whoever has noted where to go afterwards (`app_next`, `app_row`)
takes that back. Whoever has to get something ready before a song can begin, as the Library does with its list, calls `ask_tape()` before
that: after a no everything is as it was, also the list and the order of what played last. The buttons of headphones, the alarm and the
sleep timer do not ask, because nobody looks at the display then.

## Memory and time

| | |
|---|---|
| Always in memory | 1,000 bytes of variables, 400 of them the stations; and what the shell has of it, but for what it only does while the radio is on |
| While the radio is on | 7,128 of the 7,168 bytes in the decoder's place (`RADIO_PLACE`), 312 of them for what the shell only does then; the 13 KB behind that belong to the encoder while it records. Reading them takes about 3 ms |
| The program | 6,136 of 6,144 bytes for what is there with every screen, all texts among it; 5,116 of 14,000 for variables. Behind that is one of three parts, of 4,608 bytes at the most: its own screen with the picture (4,132), the menu with all lists and how a recording begins (3,040), or the search and what the chip reports (2,052) |
| Stack | 2.6 KB from `main()` on. While something is written into the player's own storage up to 20,500 of 24,576 bytes, 16,448 of them in `nand.c`; no decoder runs beside the radio |
| Recording | 60 KB, all of it borrowed; 16, 24 or 28 KB a second. The encoder takes [37 % of 144 MHz](mp3enc.md#room-and-time) |
| A round through the band | in the model 13.5 s with 4 stations and 24 s with 23; the thorough one 17.5 s |

`need()` reads the part for the screen that opens. So no part may call what leads to another screen: it would be gone when that is done. The
search tells `tick()` instead that it is over, and `tools/test_parts.py` looks at all calls. A part that cannot be read ends the screens with
"Can't open: try again", and the radio goes on.

## Tests

| | |
|---|---|
| `radio` | first station, search, dial, pause, names and texts, fading, a chip that stops answering or forgets everything, headphones, Bluetooth and speaker; songs and memos in between, and what happens when a part cannot be read |
| `stations` | "Find stations" in a city, at home, far from everything, in America and Japan, with everything that can come in between; the list in the player, on a card and on both, the power lost after every sector; random buttons |
| `tape` | the radio's sound is a number that rises, so every missing sample shows: slow cards, the player's own storage, all that can be done meanwhile, all that ends a recording |
| `host` | `radio_test.c`: search, names and texts with the model, also how many weak stations are missed. `stations_test.c`: 400,000 damaged lists, and 600 that lose power after every sector |

The model makes it no easier than the real chip does: strong stations show beside their places, the strength takes its time,
weak ones come and go, up to half of their groups are damaged, some of them unnoticed, and the player's own clock is there. In
the simulator `fm:city`, `far`, `america`, `japan` and `home` are places, `fm:fading`, `dip`, `gone`, `back` and `text` are
events. `RAMP=1` makes the sound a number, `NANDWRITE=` is how long a write to the player's own storage takes, `NANDDUE=N` how
many parts of it wait to be put in order.

## On a real player

What only a real antenna can tell, on the page **Signal**:

- Without headphones the strength (`RADIO_STRENGTH`, from bit 9 on in the second register of `radio_chip`, below) should be 5 to 7. On the page
  it is a curve, with 44 at the top. If it is higher, `SILENCE` in `radio.c` has to be, too: else searches are right, but slow.
- Compare "Find stations" with another radio at the same place. Stations that are missing or do not exist, and their strengths,
  decide about the two thresholds in `put()` (8, and 6 in the thorough round).
- The name of a good station after two to four seconds, and four of five groups or more without damage (`radio_got` and `radio_lost`,
  below).
- A recording of some minutes on the slowest card at hand, choosing a few favorites meanwhile: no gap, neither in the headphones nor in
  the file.

`tools/player.py peek` shows the same from outside: `radio_raw 3` are the registers 10 to 15, the even ones in the lower half of each word,
`radio_got` and `radio_lost` the groups since the last change of station.
