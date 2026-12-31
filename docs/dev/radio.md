# FM radio

- [Search](#search) · [Names and texts](#names-and-texts) · [The list](#the-list) · [Recording](#recording) ·
  [Memory and time](#memory-and-time) · [Tests](#tests) · [On a real player](#on-a-real-player)

An RDA5807 on two wires, which it shares with the [motion sensor](steps.md#the-sensor). Its sound comes in through the sound input, whose
DMA writes it into a ring; the output's DMA plays the ring half a turn later. Both run from the same clock, so they stay half a turn
apart, and the processor only draws.

| | |
|---|---|
| `radio.c` | the chip's registers, search, names and texts, the stations in memory |
| `radio_hw.c` | what the chip is told and asked over the two wires (`wires.c`), and the way of the sound |
| `tapes.c` | recordings, which go on when the program below is closed, and what they are called |
| `radioapp.c` | the screens, and the list's file: a program (`app.h`), read when it is opened |
| `air.h` | what the program has from `main.c` |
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

## Recording

`take()` runs wherever the player waits (`feed_also` in `feed.c`). It halves the rate of what has come into the ring, with the filter of
`eq.c`, and puts it into 112 parts of 512 bytes. They lie in memory that only a song needs: the decoder's data, what is read ahead, and
what the radio leaves of the decoder's place. `pump()` writes them, 8 KB at a time, whenever `player_fill()` is called (`fill_also` in
`player.h`): from the main loop, and during any work. That bridges 0.6 seconds, more than a slow card needs for a write.
[Without a card](recorder.md#into-the-players-own-storage), 16 KB of this memory are lent to the player's own storage, and 88 parts bridge
0.47 seconds. The sound itself does not pass through the processor and is not touched.

The file begins with a header of 16 KB, filled up with a `JUNK` chunk, so everything is written in whole sectors and pages. Until the end
is known it says "as long as possible", and the length in the folder is saved every 5.5 seconds, in the player's own storage less and less
often: that way a recording can be played after a power cut, too. It ends by itself just below 4 GB, after twelve hours.

While a card is started again after a bad contact, the recording waits for it: `card_in()` in `main.c` says so to the disk layer
before it begins.

**The question before it ends:** `ask_tape()` in `main.c` returns 1 when it has put it on the screen. It stands at the beginning of
`play_request()`, `play_from()` and `app_alone()`, and before Play on the radio's own screen: every button that takes the sound away from
the radio leads through one of these. After a yes, Play is pressed once more (`key_inject`) in the row where it was asked, so nobody has to
remember what was wanted. `app_alone()` returns 0 while it is asked; whoever has noted where to go afterwards (`app_next`, `app_row`)
takes that back. Whoever has to get something ready before a song can begin, as the Library does with its list, calls `ask_tape()` before
that: after a no everything is as it was, also the list and the order of what played last. The buttons of headphones, the alarm and the
sleep timer do not ask, because nobody looks at the display then.

## Memory and time

| | |
|---|---|
| Always in memory | 1,000 bytes of variables, 400 of them the stations; and what `main.c` has of it |
| While the radio is on | 5,876 of 6,144 bytes in the decoder's place (`RADIO_PLACE`); the 14 KB behind that belong to recordings. Reading them takes about 3 ms |
| The program | 10,396 of 10,752 bytes, 4,956 of 14,000 for variables |
| Stack | 2.6 KB from `main()` on. While something is written into the player's own storage up to 20,500 of 24,576 bytes, 16,448 of them in `nand.c`; no decoder runs beside the radio |
| Recording | 57 KB, all of it borrowed; 96 KB a second |
| A round through the band | in the model 13.5 s with 4 stations and 24 s with 23; the thorough one 17.5 s |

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

- Without headphones the number should be 5 to 7. If it is higher, `SILENCE` in `radio.c` has to be, too: else searches are
  right, but slow.
- Compare "Find stations" with another radio at the same place. Stations that are missing or do not exist, and their strengths,
  decide about the two thresholds in `put()` (8, and 6 in the thorough round).
- The name of a good station after two to four seconds, and four of five groups or more without damage (`radio_got` and `radio_lost`,
  below).
- A recording of some minutes on the slowest card at hand, choosing a few favorites meanwhile: no gap, neither in the headphones nor in
  the file.

`tools/player.py` shows the same from outside: `radio_chip` are the registers 10 and 11, `radio_got` and `radio_lost` the groups
since the last change of station.
