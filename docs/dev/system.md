# System

- [The list](#the-list) · [A new version waits](#a-new-version-waits) · [Other systems](#other-systems) · [This player](#this-player) ·
  [What counts as a fault](#what-counts-as-a-fault) ·
  [Beside a song](#beside-a-song) · [Memory and time](#memory-and-time) · [Tests](#tests)
- What it does: [the manual](../MANUAL.md#this-player)

| File | |
|---|---|
| `os/src/shell/choices.c` | the lists of Settings, and which row leads where |
| `os/src/orbit.c` | the pictures of the rows that turn: a part of the system that is read when it is needed |
| `os/src/aboutapp.c` | the page This player |
| `os/src/storesay.h` | what is said of a storage, in the same words in Settings and on that page |
| `os/src/updateapp.c` | [a new version, and the way back](start.md#how-one-gets-onto-the-player) |
| `sim/system_test.py`, `tools/test_about.py` | the tests |

Two rules: nobody has to be afraid of anything here, and whatever is said is true.

## The list

Four rows, and the picture of the chosen one below them. Three of these pictures are bodies of light that turn, made of
[lines in depth](design.md#solids): a globe for the languages, a tesseract for the player, a cube with something going round it for the
other systems. None of them needs a sentence.

They turn only while nothing plays, by the time and thirty times a second: the code that draws them lies where the storages read ahead, so a
song would throw it out each time, and it would have to be read again five times a second. With a song they stand still.

### A new version waits

The player asks about [the file of a new version](start.md#how-one-gets-onto-the-player) once. After **Not now** it says that it waits in
Settings, so something has to show where. As long as there is one, the row This player says "A new version waits", and a point of light lies
in a corner of the tile System, in that row, and at Play on the page. It stands still: it waits, and does not call. `ui_point()` draws it,
and it is the same everywhere to the pixel: six pixels of the accent color in a dark hole, or nobody would see it in the light of the chosen
row, which has the same color.

- `new_waits` has a bit for each storage with a file that can be had. `search()` in `updateapp.c` writes it down whenever the player looks for
  one: at the start, when a card has come, after a computer had the storages, and when somebody presses Play there.
- `NEW_WAITS` (`app.h`) says whether that still holds. It does not when the card is out, when another one has come and nobody has looked at it
  yet, or when nothing can be saved in the player any more.
- If Files copies, moves, renames or deletes anything while one waits, the player looks again as soon as Files ends.
- A file that turns out to be damaged when it is read does not wait any more, and neither does the version that was given up at this start.
- What lies deeper than the player looks, in a folder within a folder, does not wait: Play on the page would not find it.

## Other systems

What leads out of Nocturne has a list of its own, and its first row says **Stay here**.

| Button | What it does there |
|---|---|
| VOL | the only one that leads to a row further down |
| Play | does what the row says, and nothing else does it: neither Next nor Previous |
| Back, Previous | leads back to System |

These are the rules of [the question](design.md#the-question), so one button that is pressed again and again, or two others in turn, as in a
pocket, leave everything as it is. Whoever goes to **Original system** reads there how to come back before pressing Play, not afterwards.
`ASKS` in `shell/shell.h` is true for both.

## This player

One page and one idea: a body that turns as fast as the processor works, and round it what counts for a person. The chosen part lies at the
bottom, beside its words. M and VOL turn the ring, Previous and Next as well. For the first two seconds the signs of M and VOL stand on both
sides of the chosen part, each where it brings the next one from; the first button that somebody presses ends that at once.

| Part | Its words | How much of it is bright |
|---|---|---|
| Battery | as in Settings, Power: steps of 20 %, "Full"; "Charging" with the cable | the same |
| Built-in, SD card | as in Settings, Storage: "42 of 67 GB free" (`store_free()`), or only the size where that is not known. "None", or "Error" if it cannot be read | what is in use. Nothing if the storage is not there |
| Processor | "31% at 96 MHz": how much of its time it works, and how fast it runs now ([why that changes](../DEVELOPING.md#the-speed-of-the-processor)) | the same |
| No fault for, Running for | the time since it was switched on, or restarted | how much of the hour has gone by |

- How long the battery lasts is not said: that has not been measured with Nocturne, and what is not known is not claimed.
- **The processor:** `speed.c` counts how long it rests (`effort.time[RESTING]`), and begins anew every quarter of a second.
  `look_at_work()` takes what has come to that in each tenth of a second, and an eighth of the difference to what it knew. So the number and
  the body follow within about a second, and do not twitch. What the page itself costs is part of it.
- **Play** opens the page for a new version, and Back from there leads to this one. The button has that page's title: "Version", and "New version"
  with its point of light only if [one waits](#a-new-version-waits). Nobody is to read there of a new version that does not exist.
- As long as nothing may be written to the built-in storage, that page says to use a computer.

## What counts as a fault

The player counts what goes wrong, for [the record that it keeps of each run](../DEVELOPING.md) (`crash.h`). The page says **No fault for** as long as
there is nothing of this:

| | |
|---|---|
| `audio_underruns`, `audio_timeouts` | sound that came too late, or an output that stood still |
| `sd_errors` | the card has refused something, also when somebody took it out while it was read |
| `REC->by_hand` | the display does not get its pictures by itself any more |
| `nand_closed()` | the built-in storage does not take anything any more, or its tables are not in order. If it only waits for the battery to be charged, that is no fault |
| `nand_state`, `card_bad` | the built-in storage was refused at the start, or there is a card that cannot be read: "Error" stands on this very page |
| `bt_state` | Bluetooth is switched on and does not answer |

After that it says **Running for**, with the same time, until the next start; for a card that cannot be read, and for Bluetooth, as long as that is so.

The time is that since this start, whatever the reason for it was: switched on, crashed, Back held for 8 seconds, Play held for 30, the
battery was empty, a new version. Each of them begins with "No fault for 0 min". So it says nothing about what was before, neither that
there was a fault nor that there was none. What the run before ended with stands in the health record, for `tools/player.py`.

## Beside a song

The body is drawn 20 times a second, by the main loop, when nothing else is to be done; the ring as well only for the first second, while it
turns, and when something in it has changed by more than a pixel. Sound comes first: it is decoded ahead, and
[the processor runs faster](../DEVELOPING.md#the-speed-of-the-processor) when it gets tight. The words are looked up twice a second. Nothing
on this page reads from a storage: how much is free is known since the storage was looked at.

## Memory and time

| | bytes | at most |
|---|---|---|
| The page, a program (`.aboutapp`) | 4,724 | 10,752 |
| Its variables | 668 | 14,000 |
| Stack, with all that draws for it | 984 | 3,072 |
| The pictures of the rows, with the three bodies, and the point of light (`.figure`) | 3,732 | 4,096 |
| Always there: the list of other systems, and what leads to the page | 72 | |
| Always there: that a new version waits | 32 | |

Counted in an emulator at 96 MHz, in ms: the body takes 7.4, the ring as well 17.7, the words 3.0, all of the page 23.1. In the list the
globe takes 3.2, the tesseract 2.0 and the cube 2.1. All of it is drawn 20 lines at a time, and between these the music is fed.

## Tests

| | |
|---|---|
| `sim/system_test.py` (`system`) | what the list and the page say is compared with what the simulated player is: six sizes of storages, the battery in all its steps, no card, one that cannot be read, one that is pulled out while the page is open, 200 hours without a fault, three kinds of restarts. The ring is measured in the picture. The point of light for a new version is the same wherever it is, and goes with the card; the signs of M and VOL are there for two seconds, and lie on nothing. Nobody gets past **Stay here** with the wrong button. And a song goes on without a gap: MP3, FLAC with 96 kHz, AAC, a slow card, headphones |
| `tools/test_about.py` (`about`) | what drawing takes, on the player's own code in an emulator (needs `unicorn`) |
| `sim/version_test.py` (`it waits`), `lang_test.py`, `onebutton_test.py`, `space_test.py`, `looks_test.py` | the page for new versions, and when one waits; every word in every language; one button again and again; what is empty; how it looks |
