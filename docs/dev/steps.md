# Steps

- [The pages](#the-pages) · [The sensor](#the-sensor) · [How it counts](#how-it-counts) · [How that was measured](#how-that-was-measured) ·
  [The file](#the-file) · [The goal](#the-goal) · [Memory and time](#memory-and-time) · [Recording a real walk](#recording-a-real-walk)
- [Tests](#tests) · [Still open](#still-open) · [Left out: music in step](#left-out-music-in-step)
- What it does: [the manual](../MANUAL.md#count-your-steps)

| File | |
|---|---|
| `os/src/steps.c`, `steps.h` | what is always there: looking at the sensor, counting, saving the day |
| `os/src/stepsapp.c` | the program: what all its pages need. The rest are five parts that take turns in memory: |
| `os/src/steps_day.h`, `steps_month.h`, `steps_walk.h`, `steps_goal.h` | a day with its ring of light; the month; a walk; what can be chosen |
| `os/src/steps_file.h` | the file, the sensor, what the last days say, and what every start of the player does |
| `os/src/neon.h`, `solid.h`, `tilt.h` | figures of light, turning bodies, and which way is down |
| `os/src/wires.c` | `wires()`: one transfer to any chip on the two wires, for the radio and the sensor |
| `os/src/player.c` | `player_bell`: a sound of the player's own in the middle of a song |
| `os/host/motion_test.c` | the wires with models of both chips on them |
| `sim/gait.py`, `sim/days.py`, `sim/steps_test.py` | made-up movements, the file's format, the tests |
| `tools/test_motion.py` | the compiled code in an emulator: time, stack, what the sensor is told |
| `tools/player.py motion` | two minutes of raw motion from a real player |

## The pages

| Page | Play | M, VOL | Next, Previous |
|---|---|---|---|
| A day; it opens with today | its month | the day before, the day after | a walk, the goal, and round again |
| The month | opens the day in the light | a week back, a week on | a day on, a day back |
| A walk | begins it, stops it, lets it go on | the walk before, the one after. M in a pause ends the walk | the goal, today |
| The goal, and what else can be chosen | changes the row | the row above, the one below | today, the walk |

There is one page for all days, so that nobody has to learn a second picture: today is just the one that moves. A week has no page of its
own, as its seven small glasses stand below every day. Nothing has to be filled in before the first use. Height and goal are asked for in
one line, after somebody has walked, and VOL leads there from that line.

**The ring** is a tube of glass around the figure, and so much of it is full of light as there is of the goal. The light is a heavy liquid:
`flow()` lets its middle swing like a pendulum towards what the sensor feels as down (`tilt.h`), and what is missing is a bubble at the top.
Friction ends the swing after a second or so. On a table nothing pulls it, and it stays. Each step sends a wave from the middle to both ends
(`wave()`). That must happen at the moment of the step, but the counter is only sure some seconds later. So `felt_step()` looks for the peak
in the same smoothed values that the counter compares, and only while somebody walks: the figure goes up by one with the wave, and is put
right by the counter without a jump. Nothing of what is saved comes from there.

The ring is worked out once, a quarter of it (`learn_ring()`), and so are the figures in it (`keep()`): making them takes 7 ms, and the
light around them has to be drawn 25 times a second beside a song.

**The line below it** says one thing at a time, for four seconds each, and only what is true now (`thought()`): what is wrong, if anything
is; the time at which the goal will be reached at the pace of this moment; how many steps are left, if these take less than 100 minutes;
distance and time; the days in a row; the best day, or how much is missing to it; energy; and an offer.

**A day that reached its goal** shows a body of light that turns, another one for each day of the week (`solid.h`), always the same for the
same one. When that happens it is celebrated once: the figures fade, and only when they are gone the body opens out of the ring, turns, and
goes to its place above them, in 4.3 seconds. The lower half of `told` in the file says for which day that is done. So it is seen once, also
if nobody looked at the moment, or if the player was off since.

**The month** has a glass for each day. The light slides to the day that is chosen, as in all lists, and the large figure is that day's. In
all small glasses the liquid lies level, however the player is held (`lies_anew()`: at most ten times a second, and only if it shows).

**A walk** needs one button. Its time is the time on the feet: when somebody stands still the counter is no longer sure, `walk_time` stops,
and the title says so. Each step moves the road by half a bar. The body above its end is the next kilometer, or mile: it comes nearer, and
one goes through it. A walk that is over is a page of its own, and stays: the longer the way, the richer its body.

**The height** makes the distance right, and nobody looks for it in a list beforehand. So the player asks for it, once: after the result of
the very first walk, when Back or Play leads away from that, never before. The page has the number, as large as the goal in its ring, M and
VOL at its sides, and Play. Whichever way it is closed, the walk is there again with its new distance. `TALL` in `wish.bits` says that
somebody was asked, or has set the height in the list: then this page never comes (`walk_key()`).

## The sensor

MiraMEMS, number `0x13` in register 1: DA213, DA217, DA226 or DA280, which
[Linux](https://github.com/torvalds/linux/blob/master/drivers/iio/accel/da280.c) drives alike. The registers used here are described in
the maker's data sheet of the DA213B (revision 0.2, January 2018). It shares two wires with the radio chip and is written at `0x4e`.

| Register | | |
|---|---|---|
| `0x01` | number | read at every start and when Steps is opened, three times at most |
| `0x02` to `0x07` | x, y, z | 14 bits each, at the upper end of 16: 4096 = 1 g |
| `0x0f` | range | `0x42`: ±8 g |
| `0x10` | rate | `0x06`: 62.5 times a second |
| `0x11` | mode | `0x1c`: awake, `0x9e`: asleep, as it is when it gets its power |

Nothing else is ever written, above all not `0x7f` and what is from `0x80` on, where such sensors keep what the factory has measured.

On a real player, lying still: 499 values a second when 500 were asked for, 1.05 g in place of 1, a noise of 5 to 6 thousandths of a g.
One look takes 0.6 ms. The numbers come one byte at a time, so a look may fall into a change and give half an old and half a new value; at
most 0.06 g wrong, which the counting does not notice.

`steps_poll()` runs in `wdt_feed()`, so nothing else has to know of it, and it is never in the middle of a transfer of the radio's:
`wires()` calls nothing. If the sensor does not answer at a start, `pace.there` is 0 and it is never asked again until Steps is opened. If
it stops answering later, nothing moves any more, as far as the counter knows.

Each look also notes how the player is held, for [pages that turn with it](videos.md#turning-with-the-player). If counting is switched off the sensor
sleeps, and is awake only as long as such a page is on show: `pace.there` is `LENT` then, and nothing is counted.

A player that starts anew in the middle of a transfer finds a chip that still holds the data wire. `wires_free()` turns the clock until it
lets go, and not one time more: the chip could take a tenth bit for the beginning of something to be written. That is the first thing a
start does with the wires, before the radio's chip is switched off and the sensor woken.

## How it counts

1. 25 times a second, at a moment that varies by up to 31 ms, `steps_poll()` reads the three directions and takes the length of that
   vector, so it does not matter which way up the player lies. The irregular moment keeps machines from deceiving it: one that turns 24
   times a second would otherwise look like something slow.
2. A slow average is taken off (gravity, and the sensor's own error), and two simple low-passes take away what is too fast for legs. One
   signed byte every 40 ms goes into a row of 110, 4.4 seconds. If the main loop came late, the last value fills the gap.
3. Every 0.64 seconds `judge()` compares the last 2.6 seconds with what was 0.2 to 1.8 seconds before them. Where they are most alike is
   the time from one step to the next. A shorter time wins if it is three quarters as good, as two steps are alike, too.
4. That can still be a double step, when the leg or arm with the player swings more than the body goes up and down. It is one if it is
   longer than 0.62 seconds and so strong that it would lift a person by more than 7 cm.
5. It counts as walking if the likeness and the strength together are enough: a weak movement has to be the more regular. Three times in a
   row, and the player is sure. To go on, less is enough, and it takes five misses to end it.
6. Then every 0.64 seconds with movement in them are divided by the time of one step, in 256ths. Those of the seconds before it was sure
   have waited, and are added, 11 seconds at most.

All numbers in it are whole numbers, but for two square roots. The constants at the beginning of `steps.c` were chosen with the recordings
below.

## How that was measured

`steps.c` itself, compiled for the computer, was fed with recordings through a model of the sensor (±8 g, noise, an error of 5 % and of
0.08 g, a rate up to 3 % off, looks that fall into a change) and of a main loop that sometimes comes late. The recordings are not part of
this project:

- [Walk detection and step counting on unconstrained smartphones](https://www.repository.cam.ac.uk/items/8c12b8d3-86fd-4817-9f76-8316c96f675d)
  (University of Cambridge, GPL 3): filmed, and the steps come from the films
- [Labeled raw accelerometry data captured during walking, stair climbing and driving](https://physionet.org/content/accelerometry-walk-climb-drive/1.0.0/)
  (PhysioNet, ODbL 1.0): sensors at the hip, the wrist and both ankles; the steps come from the two ankles, and where these disagreed the
  recording was left out
- [MotionSense](https://github.com/mmalekzadeh/motion-sense) (MIT): a telephone in the front pocket; the steps come from the swings of the
  thigh, which its gyroscope felt, those of jogging from the acceleration

Ten of the 32 people in the second one were left aside until everything was finished: 1.6 % off at the hip and 2.7 % at the wrist, no
worse than the other 22 with 1.8 % and 2.5 %.

"Off" is the average of all walks, too many or too few alike; "at worst" is the one that was furthest off:

| | Recordings | Off | At worst |
|---|---|---|---|
| Walking, front pocket of the trousers | 72 walks of 24 people | 0.7 % | 3 % |
| Walking, player in the hand, a pocket, a handbag, a backpack | 117 short walks of 24 people | 2.1 % | 22 % |
| Out for about 20 minutes, with stairs, doors and standing about, at the hip | 31 people | 1.7 % | 6 % |
| The same with an arm that swings | 31 people | 2.6 % | 8 % |
| Going about: short ways and many stops, at the hip | 18 times | 3.8 % | 12 % |
| The same with an arm that swings | 18 times | 4.8 % | 28 % |
| Jogging, front pocket | 35 runs | 1.9 % | 14 % |
| Only up the stairs, for 45 seconds, front pocket | 71 times | 6 % | not noticed at all |
| Only down the stairs, for 40 seconds, front pocket | 71 times | 13 % | not noticed at all |

If too many and too few make up for each other, as they do in a day, it is −0.3 % in the front pocket, +0.9 % for the short walks, −0.8 %
at the hip and +1.8 % at the wrist when out for long, −3.7 % and +2.2 % when going about, −1.8 % jogging, +0.9 % up the stairs and −3.8 %
down.

In an hour of driving it counted 16 steps at the hip and 81 at the wrist of somebody who steers. On a washing machine it can be several
hundred. Each time somebody sets off and stops again can be up to two steps too many.

**Distance** comes from the height and from how fast somebody steps: 110 steps a minute are 0.415 of the height long, and the others in
proportion (`way()`). That is easily 10 % off, more on stairs. **Energy** (`energy()`) is a rough estimate from the weight and the pace.

## The file

`/A02OS.STP`, 32 KB, where `own_file()` says. It has 1,024 places of 32 bytes: 512, and the same 512 once more. Each day of a year has its
own, `STEPS_AT(date)`: month × 32 + day, without the year. So the file never grows, and a day is replaced a year later. Everything has a
sum at its end (FNV-1a), and what has a wrong one or stands in the wrong place does not count.

| `struct day` | |
|---|---|
| `date` | year, month, day, as `DATE()` puts them together |
| `steps`, `time` | in 256ths, and in pieces of 0.64 seconds |
| `walk_steps`, `walk_time` | the same since the walk began |
| `goal` | the one of that day, so that an old day does not change when the goal does. 0: version 0.9.0 has written it, and the goal of today counts |
| `told` | two days as `clock_days()` counts them: when somebody last thought about the goal, and in the lower half the last one that was celebrated |

No month has a number above 12, so the places from 416 on are free: there are **the last 96 walks**, `struct kept_walk` in `steps_file.h`,
at 416 + number modulo 96. Each has its number, when it began, how long it was with and without breaks, steps, and meters: these are those
of its time, also if somebody changes the height later. Only the one that is still to be seen gets another distance then (`keep_walk()`).
Version 0.9.0 passes over them, and a file of 0.9.0 is a file without walks.

Place 31, where no day is, belongs to `struct wish`: goal, height, weight, what is switched on, and when the walk began or was held. Those
that have been changed most often (`news`) are the right ones. Another card gets them as soon as Steps is opened, with a number above the
one it had, so that what was chosen last counts on every card.

- **Two places, written one after the other.** `steps_day()` reads both, and then writes the first and after it the second. Whenever the
  power goes, one of them is whole. Of the wishes only one is written, each time the other.
- **A new file is filled with zeros** (`steps_open()`). Otherwise it would hold what the storage had there before: on a card that
  has been formatted, the days of somebody else. That is 85 writes, for which some cards need seconds, and beside a song even more. So it is
  made a tenth of a second at a time, and nothing of it before the start sound is over: `pace.making` says that there is more to do, and
  `battery_tick()` goes on with it once a second. Until it is complete the day counts in memory and waits, also over midnight. When the
  player is switched off, or something is chosen in Steps, the rest is made at once.
- **Nothing is overwritten that is not known.** If more steps are in the file than the counter believes, those are added: the clock was
  set back to a day that had begun, or this is another card. If a place cannot be read, nothing is written. `pace.kept` says how much of
  today comes from the file, so nothing is added twice, also not when a write was reported as failed and had arrived all the same.
- **A walk** is written twice as well, one after the other (`keep_walk()`), as soon as it is over. If its page is opened again and it is
  not there yet, as the card was missing, it is written then.
- **When:** `file_write()` in `keep.c` calls `steps_day()` wherever the settings are saved: before switching off, before USB recovery, at
  the end of a song that had to wait. `battery_tick()` in `shell/rest.c` asks for it every five minutes and when it is midnight
  (`steps_late()`). If nothing has changed, nothing is written. A choice in Steps is written at once, and the day with it: its goal, and
  `told`. Both `keep.c` and the part of Steps for the file are in memory only while they are needed, so each of them has `steps_keep.h` for
  itself.
- **While something else is written or read:** all of it goes through FatFs, from the main loop, with `player_fill()` only between two of
  its functions. So a song can be read from the same card, and Files can copy on it. While a computer has the storages
  [as drives](drives.md) nothing is saved, as `save_later()` says so: the day waits, also over midnight, until they are back.
- **While Steps is open** `tick()` compares the storages that the days are from (`keeps`) with those that are there now, and whether the days
  can be saved there (`place()`): if a card goes, comes or is exchanged, its file is read and all of the page is drawn, whether anybody walks
  or not.
- **Both files are read** (`load_days()`), the one in the player and the one on the card, first the one that `own_file()` names. Of a day the
  one with more steps counts. The walks of the second file only fill what is missing before those of the first. So those on a card stay
  when the player begins to keep everything in itself, and the card of somebody else adds none. What was chosen comes from the first
  file, or from the second one if the first says nothing about it. Only if the player's own storage
  [has closed](store.md#what-the-listener-reads) for good and a card has taken its place, the newer one of both counts. So whatever is in the
  player is known also when nothing can be written there any more.
- **If that storage has closed only for now**, as with a weak battery, nothing is saved until the next good start, not on a card either
  ([why](storage.md#what-the-player-remembers)). Counting goes on. What was counted by then is saved after that start, if it is the same day
  and the player had power all the time.
- **Without a place**, or without 32 KB of room for a new file, the day and the wishes live in 64 bytes at `0x137dc0`, beside the health
  record. They outlive a restart and a crash, but not being switched off. Below the ring stands why (`no_days()`): **Days need a
  card** only if one would help, **Built-in: see Settings** if the player's own storage has closed, or that the card is locked.

## The goal

`judge()` sees the goal passed by the difference of two numbers, so only once: a day that begins above it, or a goal that is set lower,
says nothing. The line on the screen is `tape_news`, which also tells how a recording of the radio ended. While a song plays, `ring()` in
`player.c` mixes a small bell into its samples, also over Bluetooth, as soon as one of them is above 9,000 of 32,768. If nothing plays, or
the song ends before it was that loud, `battery_tick()` plays the chime `SND_GOAL`, but not during an alarm, the radio, or a program with
a sound of its own. With the player's sounds switched off (`set.chime_off`) there is neither.

**A goal that fits.** One that is never reached is no goal, and neither is one that is reached every day. `better_goal()` looks at the days
of the last two weeks with more than 500 steps; those with fewer the player has spent in a drawer. If the goal was reached on a quarter of
them or fewer, or on five of six or more, it offers their average and a tenth more, in steps of 500, from 2,000 to 20,000, if that leads in
the right direction. Seven such days are needed, or three as long as nobody has been at the choices. The offer is one line on the page of
today. After an answer, whichever it was, there is none for two weeks. Another line asks how tall somebody is, until they have been there.

## Memory and time

| | bytes | at most |
|---|---|---|
| What all pages need: code, tables, words | 6,124 | 6,144 |
| The part beside it: a day | 4,560 | 4,608 |
| the month | 1,164 | 4,608 |
| a walk | 3,028 | 4,608 |
| what can be chosen, and the recording | 2,484 | 4,608 |
| the file, the sensor, the start | 3,132 | 4,608 |
| Its variables | 13,332 | 14,000 |
| Stack, with all that draws for it | 1,056 | 3,072 |
| Always there: code and constants, less what was made smaller elsewhere for it | 988 | 1,000 |
| Always there: variables | 220 | 250 |
| And for [pages that turn with the player](videos.md#turning-with-the-player), with `turned.c` | 201 | |

The parts take turns in one place: `part()` loads the one that a page needs, and `HERE()` stops the simulator if one is called that is not
there. The linker sees to it that none refers to another one.

Counted in an emulator: one look takes 0.61 ms, every sixteenth one 1.08 ms, which is 1.6 % of the time at 96 MHz. When there is nothing to
do, `steps_poll()` returns after 0.9 µs.

| Drawing, ms | What moves | The whole display |
|---|---|---|
| A day | 12 | 21 |
| The month | 19 | 30 |
| A walk | 11 | 20 |
| What can be chosen | 3 | 7 |
| The height, after the first walk | | 16 |

All of it is drawn 20 lines at a time, and between these the music is fed. The ring is drawn at most 25 times a second, and only if
something in it has moved by a sixth of a degree: with nobody walking and the player on a table there is nothing to draw.

The program also wakes the sensor, in `close()`: `start()` in `shell/startup.c` loads it for that once, behind the startup picture. So what is
seldom needed stays out of the memory.

## Recording a real walk

```sh
tools/player.py motion [FILE.csv]     # with the player plugged in
python3 sim/gait.py FILE.csv          # how many steps the counter finds in it
```

The player starts, opens Steps and shows a clock. Pull out the cable, put the player where you carry it, walk, and count your steps. After
two minutes it says "Plug me in"; with the cable it goes to USB recovery by itself, and the computer fetches 3,200 looks: time, x, y, z.
That is how a counter that is wrong for somebody can be corrected.

## Tests

`sim/steps_test.py [part of a name]` (`SEED=N`: other walks) lets made-up people walk with the simulator: slowly, briskly, up the stairs,
running, with the player in the hand, in a pocket and in a bag. Then nobody walks: car, bus, train, typing, a washing machine, buttons, an
hour on a table. It goes through days, midnight, a clock set forwards and backwards, a year, damaged files, a file that is looked at after
every sector as if the power had gone, cards that are full, locked, formatted, exchanged, or pulled out in the middle of a write, a storage in
the player that closes, or that is written from now on, the walk, the walks before it, the goal, all pages in all themes, and random
buttons. Everything that the line says is compared with what is true: the
time at which the goal is reached within 100 seconds, the days in a row, the best day. The goal is celebrated once and never again, whatever
the millisecond, also after the power was gone, and an offer that was answered stays away for two weeks. Music, also FLAC, plays without a
gap meanwhile; also from the card on which the file is made and written, with FAT16, FAT32 and exFAT, in small and in large clusters, and
while Files copies there: afterwards the card has to be in order for `fsck` and for `sim/fat.py`. Each partly redrawn picture is compared
with a new one, also when a card goes, comes or is exchanged while a page is on show, and when the player has no time for the next picture
for a while. Midnight also comes while a computer has the card.

`tools/test_motion.py` runs the compiled code in an emulator: how the sensor is woken, what looking and counting cost, the recording, and
how long each page takes to draw.

In the simulator (`sim/sim.c`):

- `WALK=1`: there is a motion sensor, lying still. Without it the player has none. `WALK=FILE`: it feels what is in there, see
  `sim/gait.py`.
- `walk:112`: from now on somebody makes 112 steps a minute with it; `walk:0`: stands still.
- `walk:gone`, `walk:held`, `walk:dip`, `walk:back`: it stops answering, holds the data wire down, forgets what it was told, is well
  again.
- `steps` prints what has been counted, `expect:steps>100` checks it.

## Still open

- **Real steps on a real player.** The sensor's number, its noise and its rate come from one, everything about walking from the recordings
  above.
- Whether the 64 bytes outlive a restart there as the health record beside them does. If not, a card still keeps the day.
- Whether the sensor has power while the player is off. `power_off()` puts it to sleep, so that this would cost less than a thousandth of
  a milliampere.
- Whether the transfers can be heard in the radio's sound.

## Left out: music in step

The idea: during a walk the song gets a little faster or slower, by 8 % at most, until its beat falls on the steps. That was measured with
183 songs before a line of it was written, and then not written:

| | |
|---|---|
| Is the beat found? | Yes, mostly: in half of the songs after 12 s, in nine of ten after 21 s. Two ways to look for it, a simple one as the player could do beside playing and one with 40 bands of a spectrum, agree on 85 % of the songs |
| Is it near enough? | **No.** People walk 100 to 120 steps a minute, and two of three of these songs have 130 to 160 beats. The beat, twice or half of it, is within 8 % of the steps in 11 to 14 songs of 100 |
| Does it sound perfect? | **No.** `tempo.c` keeps the pitch by joints; for 4 % that is about 12 a second. The two pieces that are faded into each other there differ by −6.6 dB in an average song, and at four of five joints by more than −10 dB. For a voice at 1.5x nobody minds; under music that is meant to sound as ever it is a roughness. Without joints the pitch moves with the speed, by up to 1.3 semitones |

So in seven songs of eight nothing would happen, and nobody would know why.
