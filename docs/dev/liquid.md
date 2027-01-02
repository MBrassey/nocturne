# The liquid: while it charges, and in More

- [When it comes](#when-it-comes) · [What is on the page](#what-is-on-the-page) · [How it is held](#how-it-is-held) ·
  [Which way the sensor points](#which-way-the-sensor-points)
- [How it moves](#how-it-moves-liquidh) · [How it looks](#how-it-looks-liquid_lighth) · [Two files](#two-files) ·
  [In More](#in-more) · [Memory and time](#memory-and-time) · [Tests](#tests)
- What the listener sees: [Charge it](../MANUAL.md#charge-it), and [A liquid to play with](../MANUAL.md#a-liquid-to-play-with)

| File | |
|---|---|
| `os/src/chargeapp.c` | the page while it charges: what flows in and out, the figures, the solid in it, the light of the display |
| `liquidapp.c` | the program in More: how much there is of it, the music, the buttons |
| `liquid.h` | how a liquid moves: drops and a grid. It knows nothing of a display |
| `liquid_light.h` | how it looks |
| `solid.h` | the turning solid made of lines |
| `held.h` | how the player is held, and what pulls: it asks the motion sensor |
| `tilt.h` | which way the motion sensor points, and where the USB socket is. **The only place that knows either** |
| `neon.h` | the shapes of the figures, as in Steps |

## When it comes

`charges()` in `shell/cable.c` opens it, while the cable is in and the display is on: over Home when nobody has pressed a button for ten seconds,
over any list of Music, over More and Settings after thirty (or just before the light would go out, if that is sooner). It also comes at once
when somebody has said that it is just to charge.

| | |
|---|---|
| Never over | a song or the radio that is to be heard, a recording, a program, a question, a message, a computer that copies files. Nor if Settings, Screen, Charging says "Dark" (`set.charge_dark`) |
| What leads back | any button, and that does nothing else. `row_from()` has kept the screen and the row, `app_end()` goes there again; a folder is read anew. **Back** held opens Power, as everywhere |
| What ends it | music, a message (that of a card, for example), and the cable: then the liquid runs out through the socket, in half a second |
| An alarm | rings over it as it does over Home, and leads to Home |
| It cannot be read | a damaged file: then there is no page, and no message either, as nobody has asked for it. It is not tried again until the cable was out |

## What is on the page

- **How full.** What is known is the voltage of the battery, and at which one the original system has its five steps (`bat_tab` in `ui.c`).
  Between two steps the per cent go on evenly, and never leave the one that the title line and Settings show. They never go back while the page is
  there. `surface_at()` says how high the surface is then: at 0 there is a puddle of 8 pixels, at 100 the liquid stands at 88 % of the display,
  as there has to be a surface to see.
- **It flows in** at the socket within one and a half seconds; the figures count what is there. As long as it charges, every five seconds
  a push lifts the surface a little, bubbles rise, and a ring of light runs through the liquid from there.
- **The figures** stand above the solid as long as the battery is less than half full, and below it later. What of them is in the liquid
  is bent as that flows, and lies in a little shade: so they can be read anywhere. Small below them stand in turns, four seconds each, the time
  and the alarm that rings within a day (`small_line()`).
- **When it is full** "100 %" stays for six seconds, and then the time takes its place, with am or pm at its foot if the clock has 12 hours.
  Whoever moves the player sees "100 %" again for three seconds. The alarm stays below it all the time.
- **The solid** floats half in and half out of the liquid. It has a weight, is carried along, turned by what flows past it, and keeps away from
  the walls and from the figures: these push it aside. While it charges it is a cube of four dimensions that turns through itself, and
  when it is full the rhombic dodecahedron, the shape of a garnet.
- **The light** of the display is as bright as it was chosen for a minute, and whenever the player is moved. Then it goes down slowly to a third
  of that, and from ten in the evening until seven to the lowest step there is (`shine()`), if the clock is set. It never goes out: `ticks()`
  leaves it to this page.

## How it is held

`held()` in `held.h` asks the motion sensor 31 times a second. `slow` is how the player is held, evened out over a second, and `low` where down is. What moves
the liquid is `pull`: `slow`, and three times what differs from it. So a player that is tilted has its surface level with the room, and one that is
shaken throws its liquid about.

- A sensor trembles, and no table is quite level. What is less than 4 degrees off counts as straight (`STRAIGHT`), and what changes
  by less than that counts slowly (`TREMBLES`). So the surface of a player that lies or stands still is calm.
- When it lies on its back nothing pulls along the display. Then down is where its lower edge is (`LEAST`).
- Without a sensor, or if it says nothing for a second, the liquid sways by itself. In More an unseen hand holds the player then
  (`unseen()`, `HELD_BY`): every seven and a half seconds it does something else. It leans it to the right, shakes it, leans it to the left, and
  turns it right round; what the sensor would feel goes the same way as if there were one.
- The sensor is woken with the same three writes as in [Steps](steps.md#the-sensor), and put to sleep again if it was asleep before.

## Which way the sensor points

`tilt_order` in `tilt.h` says which of its three numbers is which, and what is the other way round. It was measured on an A02T. How to do that on
a player that has it in another place:

1. Plug the player in, and leave it alone until the page with the liquid comes that it shows while it charges.
2. `tools/player.py peek liquid_raw 2` shows the last three numbers in the sensor's own order: the first in the lower half of the first word, the
   second in the upper half, the third in the lower half of the second word. `1000` is 1 g, `f000` is −1 g.
3. Look three times, and write down which number is the large one, and its sign:

| The player | gives |
|---|---|
| lies on its right long side, with the display towards you | the first entry of `tilt_order` |
| stands upright, so that the display can be read | the second |
| lies on its back | the third |

An entry is 1, 2 or 3 for the first, second or third number, with a minus if that is below 0. [Videos](videos.md#turning-with-the-player) and
photos turn with the player by the same numbers. The file also has the place of the socket at the edge of the display (`SOCKET_X`,
`SOCKET_Y`), and which way it is from there into the picture: a jet, the bubbles, the ring of light, and where all of it runs out follow
these.

## How it moves (`liquid.h`)

Drops and a grid (FLIP): the drops carry the movement, so it stays lively, and the grid sees to it that no place holds more or less than it can.
There are 20 × 25 cells of 6.4 pixels, and three drops in a full one: 1,375 when the battery is full. A step is 16 ms long and has three parts:

1. `to_grid()`: each drop hands its speed and its weight to the four nearest places of the grid. The speeds lie on the sides of the cells, the
   weights in their middles.
2. `solve()`: the pull is added. Then a pressure is found for each wet cell with which as much flows out as in. It begins with that of the step
   before and is corrected ten times, each time by 1.8 times what is missing (`BOLD`): that finds the pressure from top to bottom
   in time. A cell with too many drops in it is to lose some. The surface lies somewhere between a wet cell and a dry one, and `reach()` says
   where: without that, waves lower than a cell would never come to rest.
3. `from_grid()`: each drop takes back what has changed, and only 3 % of its speed from its neighbors (`KEEP`): so it splashes.
   Then it moves. At a wall it bounces off a little.

**It cannot blow up.** Speeds end at four cells in a step, sums and pressures at what their type holds, a drop at the wall, and
hundreds of drops in one cell are still no wall. No drop is ever lost: the simulator checks after each step that all are inside,
and as many as there have to be. It is compared with nothing real; what counted was how it looks, and that it comes to rest: with a player
that stands still the fastest drop at the end is slower than a pixel in ten seconds.

## How it looks (`liquid_light.h`)

- `measure()` finds the light in each cell: how deep it lies, three slow waves of light that come in at a slant, the ring from the socket, and the
  glow in the air above.
- `melt()` makes one body of the drops: a picture with one dot for four pixels and 8 bits each, blurred, four dots at a time in one word. The
  walls are mirrors. A drop with few neighbors becomes larger, so that single ones can be seen fly.
- `colors()` makes 256 colors of the theme's, from the dark of the deep to white. In a style with a bright ground it is a colored liquid, as by day.
- `paint()` draws a strip of 20 lines. Deep inside only the light of the cells counts; near the surface each pixel is found from the body
  (`skin()`), with a bright line where the light falls on it.
- `sparks()`: every 13th drop carries one. Thirty stars stand behind it.

`body_at()` says how much liquid is at a pixel: from that the bent figures, the bent solid and the sparks know whether they are in it.

## Two files

Together they are larger than a program can be. So all that draws (`LIQUID_DRAWS`) is a file of its own, `NOCCHARDCOD`. It lies where the storages
read ahead (`disk_lend()`), as the [pictures of Settings](design.md#memory) do. A song would need that place, but the page never comes over one. If
a storage is read meanwhile (when it is looked after, for example), that code is gone. So **`drawer()` has to be asked before any of it is used**,
and reads it again; `tools/test_parts.py` checks who calls it, and the simulator that nothing was read in between.

`tick()` takes turns: in one call the sensor, two steps and the solid, in the next one the picture. In between the main loop has its turn with USB and
everything else. If something took longer, the liquid gets slower for a moment, and never leaps.

## In More

`liquidapp.c` has the same grid and up to 1,200 drops, but no figures and no solid. So one file is enough, and it can be there beside a song.

- **How much:** `amounts[]`, five steps. `pour()` lets drops in from above or takes some away below, a few with each step.
- **The sound comes first.** While a song plays, `tick()` comes once with each piece of it, every 26 ms, and `liquid_sound()` says how long the
  player had nothing to do since the last one. That, and what the liquid took itself, is the time there is; two milliseconds of it always
  stay free. `spare` is the account: a job (two steps, or a picture) may overdraw it once, and the next one waits until that is paid back.
  The visualizer has another rule (`budget` in `np_levels()`), which leaves more time free: its jobs are short. With these long ones it
  would find time for 18 pictures a second where there is enough for 28. Below 16 the liquid gets slower, too. It never leaps.
- **The beat** is what the visualizer takes for one: the four lowest bands together get louder than they have been lately. It pushes the
  liquid up from below, in the middle, and a ring of light runs through it from there (`listen()`).
- **Buttons:** Play, Next and Previous go the way of a button of headphones (`liquid_music()`), so they do what they do on Now playing. That
  opens over this program, and Back leads to the same liquid ([Under Now playing](../DEVELOPING.md#parts-read-when-needed)).
- **What the shell has for this program alone** is called `liquid_...` there, and lies in memory with it (`os/link.ld`).
- **The light** stays on as long as the player is moved, but not on a walk, and not for more than ten minutes after the last button.

## Memory and time

| | Bytes | At most |
|---|---|---|
| The page and how it moves, `NOCCHARGAPP` | 10,728 | 10,752 |
| What draws it, `NOCCHARDCOD` | 4,096 | 4,096 |
| Variables: 11,008 for the drops, 1,188 for the pressure, 1,166 for the figures | 13,872 | 14,000 |
| Stack, with a picture or a step on it | 14,316 | 16,000 |
| Always there: the setting, when it comes, the way back | 136 | |
| The program in More, `NOCLIQUIAPP` | 9,500 | 10,752 |
| Its variables: 9,600 for the drops, 1,188 for the pressure | 10,902 | 12,560 |
| Its stack | 13,736 | 16,000 |
| Always there: its icon, its place in More, how it stays under Now playing | 128 | |

Counted with the compiled code in an emulator, at 144 MHz, as the processor runs [with the cable in](../DEVELOPING.md#the-speed-of-the-processor);
two steps, a picture, and sending that:

| Battery | At rest | While it fills or is shaken, at most |
|---|---|---|
| 0 % | 16 ms | 18 ms |
| 48 % | 24 ms | 30 ms |
| 100 % | 30 ms | 33 ms |

In More there is less to draw. It takes 18 ms with the 680 drops that it begins with, and 22 with the most there can be; if it is shaken while music
beats, up to 21 and 24. The first second, as it pours in, is no dearer: 19 at most. On the battery the processor goes to 144 MHz for that by itself.

What it has to do beside a song then, with somebody who shakes the player all the time, in the simulator. Its clock takes the longest times that were
counted, for every step and for every picture (`SPENT()` in `liquidapp.c`); at rest there is time for a few pictures more:

| Beside | The song and the card | The liquid | Pictures in the first second, as it pours in | In a second after that |
|---|---|---|---|---|
| MP3 with 320 kbit/s | 24 % | 62 % | 32 | 28 |
| the same, and as much liquid as there can be | 24 % | 62 % | | 23 |
| FLAC with 96 kHz and 24 bits | 54 % | 37 % | 19 | 14 |
| the same, and as much liquid as there can be | 54 % | 37 % | | 11 |
| MP3, at 96 MHz, and as much liquid as there can be | 35 % | 56 % | | 12 |

The song had no gap in any of them. Beside the MP3 no second has fewer than 21 pictures. Beside such a FLAC there are fewer than 20: for so many the
liquid would need half of the processor.

A new picture is due every 32 ms, 31 in a second. Nobody waits longer than 5.4 ms: so long is the longest piece without `wdt_feed()`, which
looks after the watchdog and USB.

## Tests

`sim/looks_test.py liquid` plays all of the page: when it comes and when it stays away, that each button leads back to the same picture and does
nothing else, a song that rests, a computer at the cable, the light, an alarm, a card, Power, how high it stands at every step of the battery
and that it never sinks, how it lies in a tilted player, and a file that cannot be read. `liquid_never_leaves` feeds both with anything a
sensor may say, numbers that no player will ever feel among them.

`sim/looks_test.py pool` plays the program in More: how it lies, more and less of it, a player without a sensor, the music and Now playing, the
light. `sim/steps_test.py Liquid` lets somebody walk with it, and then shake it for half a minute, while a song plays: no gap in the
sound, and no step lost. `sim_work()` lets the simulator's clock run on for the time that steps and pictures take on the player.

| In the simulator | |
|---|---|
| `WALK=1` | there is a motion sensor |
| `hold:DEG` | the player is turned so far to the right; `hold:flat`: it lies on its back |
| `shake:MS` | somebody shakes it for so long |
| `WALK=FILE` | it feels what is in there |
