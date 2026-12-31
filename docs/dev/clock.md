# Clock

- [The clock's registers](#the-clocks-registers) · [The file](#the-file) · [Ringing](#ringing) · [Drawing](#drawing) ·
  [Memory](#memory) · [Tests](#tests)

| File | |
|---|---|
| `os/src/clockapp.c` | the program: five pages, setting, ringing |
| `figures.h`, `ringing.h` | the large figures; the tunes, how loud they are, and what becomes of an alarm afterwards. [Copy files](drives.md#an-alarm-meanwhile) has these, too |
| `os/src/alarm.c`, `alarm.h` | what is always there: the time, a look whether something is to ring, the running timer and stopwatch; the registers and what is kept in them |
| `os/src/power.c` | an alarm switches the player on, or ends the state in which it only looks switched off |
| `os/src/chime.c` | `SND_OWN`: a program gives the notes |
| `tools/clock.py` | `set_clock(memory)` sets the clock from the computer's, for the installer |
| `os/host/rtc.h`, `sim/clock_test.py`, `sim/dates.c` | a model of the clock, and the tests |

## The clock's registers

`alarm.h` lists them. All of them want `lasting()` and `rtc_keep()`. The clock is set while it stands (bit 4 of `CLOCK_CTL`); bits 2 and
17 are its sources and stay on. The date is year, month and day in one word, as `DATE()` puts it together; nothing else knows the layout,
and a year of four digits that comes back is understood as well. A year before 26 means that nobody has set the clock.

All about the alarm is in the clock itself, where it has to be for the alarm to switch the player on. So `settings.c` knows nothing of it,
no kept bit is used for it, and old settings stay valid:

| Register | |
|---|---|
| `CLOCK_ALARM` | when it rings next. Its seconds count how often it was put off, in steps of three minutes, so the time that was chosen is known even after the player was off |
| `CLOCK_BITS` | two bits each: days, sound, volume; and one that says that the time was chosen here. An alarm that was set in the original system is switched off |
| `CLOCK_CTL` bit 1 | it is on |

24 hours or am and pm, and figures or hands, are `set.clock` (`CLOCK_12H`, `CLOCK_HANDS`). With am and pm a week begins with Sunday, in the
calendar and in the month of Steps (`WEEK_BEGINS`).

## The file

`/A02OS.CLK`, where `own_file()` says: in the player, or on the card if that cannot be written. With neither, all works but the list of
laps, which then lasts as long as the program is open. It is `struct kept` in `clockapp.c`, 420 bytes: a mark, the alarm (time,
`CLOCK_BITS`, on or off), the stopwatch and timer (`struct ticking`), and 99 laps. As it is less than a sector, it is always the old one
or the new one, whenever the power goes. Whatever has another mark counts as no file; a change of the structure needs a new mark.

- It is written when Play has changed something and after each lap, after the picture. That may take long, so it waits until the song has
  just read on (`well_fed()` in `fed.h`). Once the file is there, `f_done()` leaves its folder alone, and a lap is one write instead of
  three. When `save_later()` says that it would be heard all the same, or could take seconds, it waits until the program ends. During a
  song the settings are left to `main.c`, or every lap would write them, too, for the place in the song.
- The registers count. Only when they know of no alarm, and the clock is set, `look()` puts the alarm from the file there.
- The laps count only if they fit to what the stopwatch shows (`split`), which goes on in memory.
- A program that is open when the player is switched off is closed first (`safe_stop()` in `powermenu.c`), so the last changes are saved.
- If the storage closes because it could not be written, the restart that repairs it (`store_tick()` in `main.c`) waits for a running
  timer or stopwatch, and as long as one of these pages or a missed alarm is on show (`NOT_SEEN`), as it does for a recording.

## Ringing

`clock_tick()` in `main.c` calls `alarm_look()` all the time, in the menus, beside a song and in the recorder. The clock's sign that the
alarm has come is not needed for it: a minute that has passed since the last look is enough. `alarm_look()` clears an alarm that is for
other days. For one that is to ring:

1. `ringing` keeps what was going on: a program, sound, a recording. Song and radio stop, the recorder saves (`recapp.c`), and the Clock
   is opened like any program.
2. While `ringing` is set, every key goes to the Clock, holding Back opens no power menu, the sleep timer waits, and pulled out headphones
   pause nothing. `guard_loud` switches the speaker on whatever is connected.
3. When the Clock ends, `app_end()` opens the program that was open before, and `go_on()` in `clockapp.c` has started the sound again, if
   it would be heard where it was before.

So a program may be closed and opened again at any moment, with the same `file_dir` and `file_name`: what it needs to go on from there
has to be saved at once, as `app.h` says.

Copy files cannot make way for the Clock without taking its drives away from the computer. So it lets the alarm
[ring on its own page](drives.md#an-alarm-meanwhile), and `clock_tick()` leaves it to it (`app_busy` above 1).

Before USB recovery the player may wait up to two minutes for the cable (`cable_in()` in `powermenu.c`). An alarm ends that.

At a start, `alarm_start()` looks before anything is on the screen. If it was the alarm (`REC->woken`, or `RUNG` as the end of the last
run, on USB power), the start is dark and silent, and `BY_ALARM` has the player go off again after "later", or if nobody is there. If that
alarm is for other days, it goes off again at once, unless Play was pressed as well. `power_off()` looks last of all, as it may come at that
very moment. The power unit notes an alarm also while the player is on. `alarm_arm()`, which follows every answer, clears that, too:
otherwise a new start within two minutes, with Back held for long for example, would ring again or go off.

A clock that stands still, as its crystal is broken or its battery was empty, must not stop anything: whoever waits for the next second
has a limit. And a clock with a day that no calendar has counts as not set (`clock_now()`): others look up their tables by it.

## Drawing

Figures and signs are lines and parts of circles in one table (`pen`), 5 bytes each. `draw()` works out for each pixel how far it is
from the nearest one: that gives soft edges and the glow at any size, without a font. The moon is a sphere lit from the side, with its
dark seas as eight soft spots. Its age is that of a mean moon with the five largest corrections, in whole numbers that run over once in
a turn: at most 0.7 hours off from 2000 to 2099.

Counted in an emulator, at 96 MHz: a new picture takes 23 to 58 ms, a strip of it at most 12, what moves on the page Clock 18 ms ten times
a second, on the stopwatch 20 ms up to twenty times a second.

## Memory

| | Bytes |
|---|---|
| The program: code, tables, words | 10,656 of 10,752 |
| Its variables | 648 of 14,000 |
| Stack, with all that draws for it | 952 |
| Always there | about 1 KB, half of it `alarm.c` |

The options for `clockapp.c`, `alarm.c` and `main.c` in `os/Makefile` make them shorter. The small variables are `int`, and the two big
ones lie behind them (`FAR`): that also makes the code that reaches them shorter.

## Tests

`sim/clock_test.py [part of a name]` compares every day of the century with Python's calendar and the moon with a table of its phases
(Meeus, Astronomical Algorithms), and goes through setting, ringing in every situation, waking, laps and timer, with every partly redrawn
picture compared to a new one. `OWN=1` does all that without a card. The file is looked at after each sector that is written, as if the
power had gone then. `tools/test_power.py` runs `power_off()` itself with an alarm that comes before, on the way out, and with the cable
in, and `alarm_start()` after an alarm for another day.

The simulator has the clock from `os/host/rtc.h`, which is at least as strict as the chip: a write right after another one is lost,
nothing counts before `rtc_keep()`, and it stops when the clock is set while it runs. New for scripts:

- `CLOCK="2026-12-31 23:59:50 07:00 6"` before, or `clock:...` in between: the time, the alarm, and `CLOCK_BITS`.
- `off:SECONDS` after the player has switched itself off: it starts again after that time, or earlier by its alarm, and the script goes
  on. `off:empty`: the battery was so empty meanwhile that the clock forgot everything.
- `reset`: a new start at any moment, as after a fault. What the clock and the power unit know is still there.
- `FLASHWRITE=25000`: a write to the built-in storage takes so many microseconds, in which no song is decoded; `DUE=1`: the next one could
  take long. Laps beside a song leave no gap at 25 ms for each sector. At 40 ms they do, and so do the settings.
- `expect:` knows `rings=`, `armed=`, `bits=`, `alarm=07:00:00`, `clock=07:00`, `date=2026-12-31`, `playing=`, `loud>N` and `loud<N`
  (volume of the sound output), `glow>N` and `glow<N` (backlight).

What only a real player can show: that the layout of the date is right (set the clock, look at it after midnight, and after the last day
of a month), that the alarm starts a player that is off, on the battery and on USB power, how loud the three volumes are, and how long it
takes to save a lap.
