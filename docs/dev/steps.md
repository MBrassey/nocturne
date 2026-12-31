# Steps

- [The sensor](#the-sensor) · [How it counts](#how-it-counts) · [How that was measured](#how-that-was-measured) · [The file](#the-file) ·
  [The goal](#the-goal) · [Memory and time](#memory-and-time) · [Recording a real walk](#recording-a-real-walk)
- [Tests](#tests) · [Still open](#still-open)
- What it does: [the manual](../MANUAL.md#count-your-steps)

| File | |
|---|---|
| `os/src/steps.c`, `steps.h` | what is always there: looking at the sensor, counting, saving the day |
| `os/src/stepsapp.c` | the program: five pages; it also wakes the sensor at every start, and reads the file |
| `os/src/neon.h` | figures and signs of light, for `stepsapp.c` |
| `os/src/wires.c` | `wires()`: one transfer to any chip on the two wires, for the radio and the sensor |
| `os/src/player.c` | `player_bell`: a sound of the player's own in the middle of a song |
| `os/host/motion_test.c` | the wires with models of both chips on them |
| `sim/gait.py`, `sim/days.py`, `sim/steps_test.py` | made-up movements, the file's format, the tests |
| `tools/test_motion.py` | the compiled code in an emulator: time, stack, what the sensor is told |
| `tools/player.py motion` | two minutes of raw motion from a real player |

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

Place 31, where no day is, belongs to `struct wish`: goal, height, weight, what is switched on, and when the walk began or was held. Those
that have been changed most often (`news`) are the right ones. Another card gets them as soon as Steps is opened, with a number above the
one it had, so that what was chosen last counts on every card.

- **Two places, written one after the other.** `steps_day()` reads both, and then writes the first and after it the second. Whenever the
  power goes, one of them is whole. Of the wishes only one is written, each time the other.
- **A new file is filled with zeros at once** (`steps_open()`). Otherwise it would hold what the storage had there before: on a card that
  has been formatted, the days of somebody else.
- **Nothing is overwritten that is not known.** If more steps are in the file than the counter believes, those are added: the clock was
  set back to a day that had begun, or this is another card. If a place cannot be read, nothing is written. `pace.kept` says how much of
  today comes from the file, so nothing is added twice, also not when a write was reported as failed and had arrived all the same.
- **When:** `file_write()` in `settings.c` calls it wherever the settings are saved: before switching off, before USB recovery, at the end
  of a song that had to wait. `battery_tick()` in `main.c` asks for it every five minutes and when it is midnight (`steps_late()`). If
  nothing has changed, nothing is written.
- **While something else is written or read:** all of it goes through FatFs, from the main loop, with `player_fill()` only between two of
  its functions. So a song can be read from the same card, and Files can copy on it. While a computer has the storages
  [as drives](drives.md) nothing is saved, as `save_later()` says so: the day waits, also over midnight, until they are back.
- **While Steps is open** `tick()` compares the storage that the days are from (`keeps`) with the one that is there now (`place()`): if a
  card goes, comes or is exchanged, its file is read and all of the page is drawn, whether anybody walks or not.
- **Without a place**, or without 32 KB of room for a new file, the day and the wishes live in 64 bytes at `0x137dc0`, beside the health
  record. They outlive a restart and a crash, but not being switched off.

## The goal

`judge()` sees the goal passed by the difference of two numbers, so only once: a day that begins above it, or a goal that is set lower,
says nothing. The line on the screen is `tape_news`, which also tells how a recording of the radio ended. While a song plays, `ring()` in
`player.c` mixes a small bell into its samples, also over Bluetooth, as soon as one of them is above 9,000 of 32,768. If nothing plays, or
the song ends before it was that loud, `battery_tick()` plays the chime `SND_GOAL`, but not during an alarm, the radio, or a program with
a sound of its own. With the player's sounds switched off (`set.chime_off`) there is neither.

## Memory and time

| | bytes | at most |
|---|---|---|
| The program: code, tables, words | 9,784 | 10,752 |
| Its variables | 13,376 | 14,000 |
| Stack, with all that draws for it | 880 | 3,072 |
| Always there: code and constants, less what was made smaller elsewhere for it | 988 | 1,000 |
| Always there: variables | 220 | 250 |

Counted in an emulator: one look takes 0.62 ms, every sixteenth one 1.1 ms, which is 1.6 % of the time at 96 MHz. When there is nothing to
do, `steps_poll()` returns after 0.9 µs.

| Drawing, ms | What changes | The whole display |
|---|---|---|
| Day | 27 | 35 |
| Week | 15 to 32 | 23 to 41 |
| Month | 38 to 47 | 46 to 56 |
| Walk | 25 to 28 | 33 to 36 |
| Settings | 7 | 15 |

The more days have reached the goal, the longer it takes. All of it is drawn 20 lines at a time, and between these the music is fed. While
somebody walks, a new picture comes every 0.64 seconds at most.

The program also wakes the sensor, in `close()`: `start()` in `main.c` loads it for that once, behind the startup picture. So what is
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
every sector as if the power had gone, cards that are full, locked, formatted, exchanged, or pulled out in the middle of a write, the walk,
the goal, all pages in all themes, and random buttons. Music, also FLAC, plays without a gap meanwhile; also from the card on which the
file is made and written, with FAT16, FAT32 and exFAT, in small and in large clusters, and while Files copies there: afterwards the card
has to be in order for `fsck` and for `sim/fat.py`. Each partly redrawn picture is compared with a new one, also when a card goes, comes or
is exchanged while a page is on show, and when the player has no time for the next picture for a while. Midnight also comes while a
computer has the card.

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
