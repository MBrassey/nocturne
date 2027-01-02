# Clock and alarms

- [The clock's registers](#the-clocks-registers) · [The files](#the-files) · [The rules](#the-rules-of-the-alarms) · [The
  sound](#the-sound-of-an-alarm) · [Ringing](#ringing) · [Drawing](#drawing) · [Memory](#memory) · [Tests](#tests)

| File | |
|---|---|
| `os/src/clockapp.c` | the Clock: five pages, and setting the time |
| `os/src/alarmsapp.c` | Alarms: the list, one alarm, its sound and its volume |
| `os/src/ringapp.c` | what rings, an alarm or the timer. The shell opens it over everything else |
| `alarms.h` | what is kept of the alarms, and which one comes next: for these three, and for [Copy files](drives.md#an-alarm-meanwhile) |
| `alarmplay.h` | an alarm by way of the player, which has its own song again afterwards: for Alarms, and for what rings |
| `figures.h`, `tunes.h` | the large figures; the tunes, and how loud they are |
| `os/src/alarm.c`, `alarm.h` | what is always there: the time, a look whether something is to ring, the running timer and stopwatch; the registers and what is kept in them |
| `os/src/power.c` | an alarm switches the player on, or ends the state in which it only looks switched off |
| `os/src/chime.c` | `SND_OWN`: a program gives the notes |
| `tools/clock.py` | `set_clock(memory)` sets the clock from the computer's, for the installer |
| `tools/silent_alarms.py` | makes [alarms that nobody hears](#tests), to try them on a player |
| `os/host/rtc.h`, `sim/clock_test.py`, `sim/alarms_test.py`, `sim/wakes.py`, `sim/dates.c` | a model of the clock, the tests, and the alarms for every test |

## The clock's registers

`alarm.h` lists them. All of them want `lasting()` and `rtc_keep()`. The clock is set while it stands (bit 4 of `CLOCK_CTL`); bits 2 and
17 are its sources and stay on. The date is year, month and day in one word, as `DATE()` puts it together; nothing else knows the layout,
and a year of four digits that comes back is understood as well. A year before 26 means that nobody has set the clock.

The clock knows one time only, so it has the next alarm, and that is worked out anew whenever something changes and at every start
(`alarms_next()`). It has to be there for the alarm to switch the player on, and with enough about it to ring even if no file can be read. So
`keep.c` knows nothing of it, no kept bit is used for it, and old settings stay valid:

| Register | |
|---|---|
| `CLOCK_ALARM` | the minute **before** the alarm: a dark display uses it to become light. The lowest two bits of its seconds are the lower part of how loud it is. If no file can, the next two say how often in a row nobody was there, and the two after them how often it was put off: then it comes eight minutes after the last time, and is back at its own time the next day. The other values of these four are a [sign that the file is older](#the-files) |
| `CLOCK_BITS` | `ALARM_LAID`: laid out like this, and not as up to version 0.9; `ALARM_KNOWN`: chosen here, as an alarm of the original system is switched off; four bits of the day it is for; `ALARM_AGAIN`: it repeats; and the upper bit of how loud it is, in eight steps |
| `CLOCK_CTL` bit 1 | it is on |

If no file can be kept, or its card has gone, this one is all there is (`only()`). It stays on its day, also when the player starts anew or
a computer has the storages, and one that repeats comes every day after that. Nothing is written for it, as another card may bring the file
back.

`updateapp.c` clears `CLOCK_BITS` before an earlier version starts again: that would read them in its own way, and ring at a wrong time.

12 or 24 hours, and figures or hands, are `set.clock` (`CLOCK_12H`, `CLOCK_HANDS`). A new player has 12 hours. Up to version 0.9 it had 24:
so settings from before that change once (`usual` in `keep.c`, `renewed()` in `tools/kept.py`), and whoever chooses 24 hours afterwards
keeps them. Another language brings what is [usual there](langs.md#a-new-language), unless the clock did not tell the time as it is usual in
the language before: then somebody wanted it so, and it stays. The day a week begins with, in the calendar and in the month of Steps
(`WEEK_BEGINS`), comes with the language as well, but in English it is Sunday only with am and pm.

## The files

Both are [where `own_file()` says](storage.md#what-the-player-remembers). Each is as it was or as it is to be, whenever the power goes, because
what changes is less than a sector.

**`/A02OS.ALM`** has the alarms, up to 24 (`struct table` in `alarms.h`): a mark, the next moment, one that was put off, one that nobody has
heard, 16 bytes for each alarm, and a sum. Behind that sector lie the songs, a sector each: folder and name. A song that is new gets a
sector that nothing leads to, and only then the table is written. Whatever has another mark or a wrong sum counts as no file. A moment
is one number, minutes since a Monday in 1995, so no rule has to know about months.

- It is written a second after the last key. When that would be heard in a song (`save_later()`), only the clock is told, and the file waits
  until Alarms is left. Beside a song it is read and written in the same way as the laps below.
- Without any storage that can be written, only the next alarm is kept: the clock has it. Alarms says so when it saves. The same if the file
  has been deleted: that alarm is in the list and rings, but nothing is written before somebody changes something.
- At each start the shell loads Alarms and calls its `close()` without opening it. That works out the next one: the battery may have been
  empty, or the last run may have ended before the clock was told. It also finds one that was missed while the player was off: that is the
  one in the clock's registers (`registered()`), or, if they are empty, the one that the file has as its next.
- The same when a card comes, or as soon as the program that is open then is closed (`look_for_update()` in `shell/storages.c`): meanwhile the clock
  may have gone on by itself, and it does not know on which days an alarm repeats, nor of a second one. So a file that a computer has put
  there counts at once.
- **A file that is older than the clock:** somebody has set the clock, and that could not be saved, as with a weak battery. Then the days in
  the file mean nothing, and when `table_save()` has failed it leaves a sign in the registers, until it can save. So whoever needs the
  alarms reads them with `table_now()`: with that sign each one for a single day is for the next time that it is so late, as it would be if
  the file had been saved, and it is over at the end of the day after the one on which the clock was set. Or it would ring every day.
  What else the registers know better stays as it is there (`agree()`).
- **That sign** has no bit of its own, as all are in use. But nobody can have been missing more often than an alarm was put off. So the
  six values that would say so are free, in the seconds of `CLOCK_ALARM` (`unheard()` in `alarms.h`). Bits 2 and 3 are 3 less the days from
  the one on which the clock was set to this alarm, and bits 4 and 5 say how often nobody was there. An alarm that is put off while the
  file cannot even be read has no room for the sign.
- **Numbers that this version does not know** are in the file after somebody has gone back from a later one, or if somebody else has made
  it. Whatever they are, the alarm rings, and nothing is looked up behind the end of a table. An unknown tune is the first one (`TUNE()` in
  `tunes.h`), an unknown way to fade in the usual one (`RISE()` in `alarms.h`), and the file keeps the number until somebody chooses anew. So
  a later version can have more of both without a new mark. What no version writes in the rest of it, as an hour behind the end of the
  day, is set right as soon as the file has been read (`in_range()`). A new structure needs a new mark and another name, too: for an older
  version such a file counts as none, and the first alarm that somebody changes there would be written over all of them.
- **From an earlier version:** if there is no such file, that `close()` takes over the one alarm of before, from the registers, or after an
  empty battery from `/A02OS.CLK`: its time, its days (every day, Monday to Friday, the weekend, once), its tune, how loud it was, and
  whether it was on. "Last song" becomes First light.

**`/A02OS.CLK`** has the Clock's laps: `struct kept` in `clockapp.c`, 420 bytes: a mark, the place of the former alarm, the stopwatch and
timer (`struct ticking`), and 99 laps. The Clock writes no alarm there any more, so that one that was taken over cannot come back. Whatever
has another mark counts as no file; a change of the structure needs a new mark.

- It is written when Play has changed something and after each lap, after the picture. That may take long, so it waits until the song has
  just read on (`well_fed()` in `fed.h`). Once the file is there, `f_done()` leaves its folder alone, and a lap is one write instead of
  three. When `save_later()` says that it would be heard all the same, or could take seconds, it waits until the program ends. During a
  song the settings are left to the shell, or every lap would write them, too, for the place in the song.
- The laps count only if they fit to what the stopwatch shows (`split`), which goes on in memory.
- A program that is open when the player is switched off is closed first (`safe_stop()` in `powermenu.c`), so the last changes are saved.
- If the storage closes because it could not be written, the restart that repairs it (`store_tick()` in `shell/storages.c`) waits until nobody looks,
  for a running timer or stopwatch, and as long as one of these pages or a missed alarm is on show (`NOT_SEEN`), as it does for a
  recording.

## The rules of the alarms

Each has its test in `sim/alarms_test.py`.

| | |
|---|---|
| Any button | later ("snooze"): it comes again after as many minutes as that alarm says, 3 to 20. Not in the first second and a half, as that press was meant for something else, and not one that is down since before it rang, until it was let go once: that is a pillow |
| **Back** or **Play**, held for a second | off. That is all for everything that rang or was put off. One for a single day is switched off then |
| Two at the same minute | ring once, and the answer is for both |
| One comes while another rings | the answer to that is for it, too |
| One comes while another was put off | it rings by itself, and its answer is for both |
| Nobody there | it rings for three minutes at its full volume, during a recording for half a minute, rests, and comes again, three times in all. Then "Missed", until somebody has pressed a button, also after a new start. The next one rings over that page |
| The minute before | only a dark player in which nothing sounds uses it: it gets light. A button does nothing then but light, and held it is off for this day |
| Skip next | that day is left out, and the next one is not |
| Another time or date is set | nothing rings for that, and nothing was missed. One for a single day is for the next time that it is so late. A day that is left out stays that if it is one of the next seven, and no other day is left out for it. One that was put off waits as long once more |
| 12 or 24 hours | only what is shown changes. Wherever a time of the day stands, am or pm stands behind it: `clock_full()`, or `clock_half()` beside large figures. It is left out on purpose in two titles: on Home while the sleep timer runs, as its minutes, the bell and the sign of Bluetooth need the room; and above a timer ("Until 6:30"), which is never more than two hours away |
| The player was off, and could not start | if it starts within ten minutes, it rings; later it was missed. The clock's chip knows no days, so it switches the player on again at that minute of the next day: then the next one is worked out in the dark (`ALARM_LATE`), and the player goes off again if that is not to ring now. Without that one miss would end an alarm that repeats |
| The battery was empty | when the clock is set again, all are there again, also if that cannot be saved; what had been put off is over |
| The card with the file was out | what has rung meanwhile by the registers is over, also one that was put off before that, and the next one is worked out as soon as the card is back. What was put off without the file comes as the page has said |
| The player was busy | a card that is being formatted, for example: it rings afterwards |
| A new start while it rings | it goes on |
| The file and the clock's registers do not say the same | the registers are written first, so the file could not be saved, or it comes from elsewhere. An alarm that only they know rings all the same, with First light, and after that the file counts again. Until then it stays, also if somebody looks into the list, or a computer gets the storages |

**Setting one without knowing the buttons:** it is on from the first press, and Play alone leads from the hour to the minutes and to the days.
There the first day on which it could ring is lit, or the next one that is not chosen yet (`to_days()` in `alarmsapp.c`). So Play pressed once
too often adds a day, and the next morning stays what it was. In the list of sounds the songs are the first row: below the
six tunes nobody would see them.

## The sound of an alarm

**It must never be silent.** The player itself plays the song (`player.c`), from its beginning, or a long one from the second it was chosen
at, and `song_watch()` looks at what comes out. First light, the built-in tune, begins within a second if the card is out, the file is
gone, damaged or of an unknown kind, or if the storage needs more than 250 ms to open it and to read its first piece. It takes over when
nothing comes from a song for two seconds, whatever the reason, or when the song itself is silent for six, or so soft that nobody hears it. The page says why, the volume
stays, and the list shows "Song missing" until another one is chosen. A song that ends begins again.

In the list the name of a sound stands beside the day. Where there is no room for both, as for "Tomorrow" and "Memo 10", the day is a short
"Wed". A name that is too long even then is cut there, as in every list, and runs through in the chosen row.

If the program that rings cannot be loaded, there is a signal that is always in memory and needs no file and no setting (`ring_alone()` in
`shell/programs.c`): one beep after the other on the loudspeaker, also with headphones in, until any button is pressed, or for six and a half minutes.
Alarms is loaded for a moment meanwhile. It works out the next one, and makes the signal as loud as this one was to be. If it cannot be read
either, one that repeats still rings every day on which the clock switches the player on for it.

**New daily:** once it is off, the next song of its folder is looked for and written into the file, while there is time.

**How loud:** each alarm has its own volume, in the steps of the player's. While it rings that of the player is set aside; it never
changes, so nothing has to be put back after a fault. The loudspeaker plays whatever is connected (`guard_loud`). Headphones get the same
signal, as there is one volume for all outputs, so with headphones in the jack or by Bluetooth it stays below the limit for the ears
(`in_limit()`). "Fade in" goes from quiet to the chosen volume in 30 seconds, a minute or three.

**Listening to it before:** the tune or the song sounds as loud as the alarm will be, in what the listener has connected, and within the
listener's own limit there. A song that plays gives way, and `swap()` puts it back with its place.

## Ringing

`clock_tick()` in `shell/programs.c` calls `alarm_look()` all the time, in the menus, beside a song and in the recorder. The clock's sign that the
alarm has come is not needed for it: a minute that has passed since the last look is enough. For one that is to ring:

1. `ringing` keeps what was going on: a program, sound, a recording. Song and radio stop, the recorder saves (`recapp.c`), and `ringapp.c`
   is opened like any program. Until its page is there `clock_tick()` asks for it again in every turn: what begins by itself a moment later in
   the same one, as a film that follows another one, takes its place (`open_app`). `sim_check()` in `shell/main.c` looks for that in every test.
2. While `ringing` is set, every key goes to that, holding Back opens no power menu, the sleep timer waits, pulled out headphones
   pause nothing, and `settings_save()` does nothing: the song that plays is not the listener's. Headphones that were lost and are back send
   a Play, so that the radio goes on in them: that is no answer.
3. When it ends, `app_end()` opens the program that was open before, and `app_next` still says what is to follow that, as Files after a
   photo that was opened there. The sound begins again in `close()`, if it would be heard where it was before: what was in headphones does
   not go on from the loudspeaker, and what the loudspeaker played goes on if somebody has answered.

The solid on its page grows with what is heard. It has thirty pictures a second, as all that moves in the Clock; beside a song one with each piece of that, but
at most for a third of the time. A picture is only the square around the solid, and the line of a name that runs. All of the page is drawn when something
else in it has changed (`stands()`). In the minute before, it comes out of the dark in 112 steps, four each second, and in the display's own shades
(`dawns()`).

So a program may be closed and opened again at any moment, with the same `file_dir` and `file_name`: what it needs to go on from there
has to be saved at once, as `app.h` says.

Copy files cannot make way without taking its drives away from the computer. So it lets the alarm [ring on its own
page](drives.md#an-alarm-meanwhile), and `clock_tick()` leaves it to it (`app_busy` above 1).

Before USB recovery the player may wait up to two minutes for the cable (`cable_in()` in `powermenu.c`). An alarm ends that.

At a start, `alarm_start()` looks before anything is on the screen. If it was the alarm (`REC->woken`, or `RUNG` as the end of the last
run, on USB power), the start is dark and silent, and `BY_ALARM` has the player go off again after "later", or if nobody is there. If that
alarm is for a day to come, it goes off again at once, unless Play was pressed as well. Is it for one of the last seven days, something went
wrong then, and the next one is worked out first. `power_off()` looks last of all, as it may come at that very moment. The power unit notes an alarm also while the player is on. `alarm_arm()`, which follows every answer, clears that, too:
otherwise a new start within two minutes, with Back held for long for example, would ring again or go off.

A clock that stands still, as its crystal is broken or its battery was empty, must not stop anything: whoever waits for the next second
has a limit. And a clock with a day that no calendar has counts as not set (`clock_now()`): others look up their tables by it.

## Drawing

Figures and signs are lines and parts of circles in one table (`pen`), 5 bytes each. `draw()` works out for each pixel how far it is
from the nearest one: that gives soft edges and the glow at any size, without a font. The solids, and the orbit on which the star of the
seconds runs, are those of `solid.h` ([Solids](design.md#solids)): Monday has the tetrahedron, Sunday the tesseract, and so has a clock that
is not set. Behind the hands the same solid is faint. The glass of the timer is worked out pixel by pixel, too: how far each is from the rim,
and how deep below the surface. That is the sum of two sines, and another one stands behind it. Most pixels are
too far from any line to get light from it. How far one of them is tells how many of the next ones can be passed over.

**Whatever moves goes by the time**, thirty times a second: the solid and the star, the hands, the last two figures of the stopwatch, the waves in
the glass. `look()` takes one moment for all of it (`clock`). While a page is drawn, each thing that moves notes its own place (`moves()`), and the next
picture draws only these boxes of each strip (`tick()`, `gfx_box()`), and all of a row's width where a second or a minute has changed it. The stars
and the orbit move so slowly that they are drawn ten times a second, as they were at that moment (`late`): so a part that is drawn by
itself fits what is around it. Beside a song a picture begins with a piece of it, and `app_time()` says for how long strips may be drawn until the next
one, by the same rule as for [the visualizer](visualizer.md): a song that needs much leaves fewer pictures, never a gap.

The title of the first page tells what comes next (`title_next()`): a timer that runs or the alarm, whichever is first, with their sign and
no word, so that there is room in every language; an alarm that is more than a day away with the day of the week. It is what the registers
say (`alarm_wait()`), so the Clock need not read the alarms. Then the line below the time is the whole date. If nothing comes, the title is
the day of the week, and the line the date without it.

The page of the alarm in the Clock, and that of one in Alarms, say in their titles how long it is until then, or on which day. While the radio
is recorded [a title has 12 pixels less](langs.md#a-new-text), and "In 18 h 59 min" would be too long in 22 of 31 languages. Then its last
word goes (`no_last_word()` in `names.h`), and the day has its short name. A number is never cut.

Counted in an emulator at 96 MHz, two cycles for an instruction, as a real player has shown for [the liquid](liquid.md):

| What is on show | A picture of what moves | of the processor |
|---|---|---|
| Clock: figures, by the solid of the day | 5 to 7 ms | 16 to 22 % |
| ..with hands | 13 to 14 ms | 40 to 46 % |
| Stopwatch that runs; with laps | 11 ms; 6 ms | 36 %; 19 % |
| Timer that runs | 10 ms | 31 % |
| The next alarm, a timer that waits: only the stars, ten times a second | 9 to 11 ms | 10 and 11 % |
| All of a page, after a button and once a minute | 23 to 42 ms | |
| What rings, by the solid of the day and how loud it is | 3 to 5 ms | 9 to 17 %, beside a song up to 22 % |
| ..in the minute before, and all of its page four times a second | 7 ms; 42 ms | 34 % |

## Memory

| Bytes | Clock | Alarms | What rings |
|---|---|---|---|
| Program | 9,464 | 10,520 | 10,472 of 10,752 |
| Its constants and texts, behind the variables | 996 | 1,124 of 1,536 | in the program |
| Its variables | 4,600, most of them for the lines of the solid | 3,848 | 7,432, most of them for the song |
| What sets the clock | 1,876 of 5,120 | | |

What is always there is a little more than 1 KB, half of it `alarm.c`. `usbalarm.c` has 3,021 bytes, [beside what answers the computer](drives.md#memory).

The constants of the Clock and of Alarms are parts of their own (`clockapp_words`, `alarmsapp_words`), which `open()` reads. Both come to the
same place, `app_words` behind the variables of either: `own()` in `lang.c` takes only what lies there for a text of theirs, and all else
stays English. What rings has all of its own in the program, so nothing has to be read after that but the song: `tools/test_parts.py` looks
after that.

What sets the clock, and works out anew when each alarm rings next, is needed once in a year. It is a part of its own (`clock_set`), which `set_code()` reads
to where all pictures are made when somebody presses Play on the date. So nothing of it may draw. If it cannot be read, the page says so and stays, the clock
goes on as before, and the next Play tries again.

The options for `clockapp.c`, `alarmsapp.c`, `alarm.c` and the shell in `os/smaller.mk` make them shorter. The small variables are `int`, and the two big
ones lie behind them (`FAR`): that also makes the code that reaches them shorter.

## Tests

`sim/clock_test.py [part of a name]` compares every day of the century with Python's calendar, and goes through setting, laps and timer.
`OWN=1` does all that without a card. `sim/alarms_test.py [part of a name|another]` has the alarms: each rule above, songs that are gone,
damaged or slow, ringing in every situation, waking, every page beside songs of four kinds, and random keys. `SEED` chooses those. Every
partly redrawn picture is compared to a new one, and each file is looked at after each sector that is written, as if the power had gone
then. `sim/wakes.py` makes the file of the alarms and the clock's registers for any test, and reads them. `tools/test_power.py` runs
`power_off()` itself with an alarm that comes before, on the way out, and with the cable in, and `alarm_start()` after an alarm for another
day.

The simulator has the clock from `os/host/rtc.h`, which is at least as strict as the chip: a write right after another one is lost,
nothing counts before `rtc_keep()`, and it stops when the clock is set while it runs. New for scripts:

- `CLOCK="2026-12-31 23:59:50 06:59:02 215"` before, or `clock:...` in between: the time, `CLOCK_ALARM`, and `CLOCK_BITS`. `chip()` in
  `wakes.py` makes the last two; with an alarm as earlier versions laid it out, it is taken over.
- `off:SECONDS` after the player has switched itself off: it starts again after that time, or earlier by its alarm, and the script goes
  on. `off:empty`: the battery was so empty meanwhile that the clock forgot everything.
- `reset`: a new start at any moment, as after a fault. What the clock and the power unit know is still there.
- `FLASHWRITE=25000`: a write to the built-in storage takes so many microseconds, in which no song is decoded; `DUE=1`: the next one could
  take long. Laps beside a song leave no gap at 25 ms for each sector. At 40 ms they do, and so do the settings.
- `expect:` knows `rings=`, `armed=`, `bits=`, `alarm=07:00:00`, `clock=07:00`, `date=2026-12-31`, `playing=`, `loud>N` and `loud<N`
  (volume of the sound output), `loudest<N` (the highest that a sound was given since `forget`), `glow>N` and `glow<N` (backlight),
  `secs>N` (place in the song), `aloud`, `quiet`, `speaker`, `headphones`, `light`, `dark`.

**On a player where nothing may be heard:** `tools/silent_alarms.py` makes a file of alarms for one day whose volume is 0. Nobody can choose that
on the player, whose least is 1. Everything goes on as it always does, the song is played, too, but the sound output is closed. How to put
it there and how to end it stands at the top of that file. If it cannot be read when it is time, the clock's registers ring, and they know
no silence: First light is heard, softly.

What only a real player can show: that the layout of the date is right (set the clock, look at it after midnight, and after the last day of
a month), that the alarm starts a player that is off, on the battery and on USB power, how loud the steps of the volume are across a room,
whether the minute before looks like dawn in a dark one, and how long it takes to save.
