# The safety net

- [Why](#why) · [What it does](#what-it-does) · [What somebody sees](#what-somebody-sees) · [Every state](#every-state) ·
  [The first instructions](#the-first-instructions) · [What it leaves in memory](#what-it-leaves-in-memory) ·
  [Where it lies](#where-it-lies) · [The two variants](#the-two-variants) · [What never changes](#what-never-changes)
- [On a real player](#on-a-real-player) · [Tests](#tests)
- What comes after it: [Starting](start.md). How it gets onto a player: [the boot area](installer.md#the-boot-area)

## Why

Before our boot loader (`os/boot/stub.c`) has its turn, the player's own boot program puts the tables of the built-in storage in order. With
certain damage it waits there for ever, feeds the watchdog meanwhile, and looks at no button. Without the net only opening the case would help
then.

## What it does

`os/boot/net.c` lies inside the boot program itself and comes first in every start. It counts the start, sets a timer of its own, and lets the
boot program go on. The timer looks on a hundred times a second, whatever the boot program is doing, and ends the start if

| | | the next start |
|---|---|---|
| Play has been down for 5.5 s | `HELD` | USB recovery, with words |
| nothing has been asked of the storage for 2 s | `STILL` | an ordinary one; after three of them USB recovery, with words |
| it takes longer than 5 minutes | `LONGEST` | the same |
| it crashes | | the same |
| neither copy of the system can be used | | USB recovery, with words |

Whatever comes first counts, also while Play is down.

The longest that a good storage kept the boot program waiting was 0.15 s on a real player, and the longest honest work, the lists of all four
chips made anew, 72 s in a model. When it takes longer than 10 s, the light goes up and down, so that the display does not look frozen.

When it is the boot loader's turn, the count begins anew, the timer goes, and the boot program's memory is as if the net had never been
there. Only its interrupt table stays: a crash of whatever else was taken for the boot loader counts, too, and so does one at the start of the
installed version. The boot loader has [a table of its own](start.md#boot-loader) only while updates are concerned.

Rules that everything in it follows:

- Nothing waits for anything but the timer, and only the timer feeds the watchdog in such a wait. So a dead timer ends in a restart, after about
  11 s.
- The words come from the net itself and need no storage. USB recovery needs no words. If the display does not work, it begins without.
- USB recovery is a routine in the chip's ROM that waits for ever and feeds the watchdog. So the net puts a timer beside it, as
  `recovery.c` does, and only goes there once that timer has come twice with the stack and the masks that it will have there.
- No `wfi`, no change of the processor's speed, never switched off with a cable in.

There are two signs for a cable. The first one is a bit that all boot programs go by. The second one is a voltage, which only counts once it
has been seen to be low without a cable. After the five minutes for a cable both have to say that there is none: in doubt the player restarts,
and the next start asks the first sign once more.

## What somebody sees

**If nothing works any more**, the player can still be reached, whatever has happened to the system on it:

1. Pull the cable out. While it is in, a player that hangs does not react to Play, however long somebody holds it.
2. Hold **Play**, and keep it down until the display says **USB recovery**. If the player was off, that takes about ten seconds. If it
   hangs, it can take up to 40: the player's chip ends that after 30 seconds at the latest, and then the start has its six seconds. If the
   player only goes off with that, let go and hold Play once more. With some damage each start ends by itself just before Play counts. Then
   the display says after three of them, some 20 seconds, that **the start failed 3 times**. That is just as good.
3. Let go, put the cable in, and run `nocturne install` on the computer. It puts the system back.

Nobody even has to hold anything if the start itself does not work: after three starts in a row that came to nothing the player goes to USB
recovery by itself.

| It says | |
|---|---|
| **USB recovery**, with a computer, a cable and a player | Play was held down |
| **The start failed 3 times** | three starts in a row came to nothing, so the player has come here by itself |
| **Ready for the computer** | the cable is in. Run the installer |
| **Connect the USB cable** | put the cable in: the display changes by itself. After five minutes without one the player switches off |
| **Or hold Play to start** | hold Play for a second, and the player tries an ordinary start |

- An ordinary start takes two thousandths of a second longer than without the safety net.
- If Play is down for less than about six seconds after switching on, nothing is different from before.
- If the cable leads to a charger and not to a computer, the player tries an ordinary start after five minutes.
- After six starts in a row that came to nothing the display stays dark, but the computer finds the player all the same.
- A start with an empty battery is not a failed one: the player just goes off, as ever.
- `nocturne restore` gives the player its own start program back. Then the safety net is gone, too.

## Every state

What somebody sees depends on the storage, the starts before, Play, the cable, the battery and the word at `0x130000`. The rules, in this
order:

1. **With a cable, and either the word at `0x130000` or six failed starts:** USB recovery by the boot ROM alone, with a dark display. The
   count begins anew.
2. **Battery empty, no cable:** the player goes off, before anything is done with the storage. The start does not count.
3. **Play was held, or neither copy of the system could be used, in the start before:** "USB recovery" with the drawing.
4. **Three starts have failed:** "The start failed 3 times".
5. **Else** an ordinary start. It fails if the storage never gets ready, a transfer never ends, the tables lead the boot program round in
   circles, or it crashes. If the storage does not answer at all, the display is black instead of showing the startup picture.

3 and 4 go on to USB recovery if there is a cable, else they wait for one. `told()` in `tools/test_net.py` is these rules in Python, and the
test compares them with what the emulated player shows.

## The first instructions

`first` in `os/boot/net_entry.S` is all that stands between a mistake in the rest of the net and a player that nobody can reach: the player
takes the first copy of its boot program whose sum is right, whatever becomes of it then. So these lines are few, use no stack, call nothing,
and take nothing for granted but one register. They count the start. After six starts that came to nothing they go to USB recovery by
themselves, because then the net is at fault, too. `tools/test_net.py` runs them with thousands of different contents of memory and registers.

## What it leaves in memory

Eight words at `0x137da0` outlive a restart (`struct notes` in `net.c`). After switching on they hold anything, so what matters is there twice,
the second time with every bit turned round.

| | |
|---|---|
| `starts` | starts in a row that came to nothing, with this one |
| `wish` | what the next start is for: Play was held, starts have failed, or an ordinary one whatever has been before |
| `colour` | the chosen theme, so that a start after a failed one need not ask the clock's registers again |
| `took` | the last start that came to its end: hundredths of a second, and above them the longest time without a request to the storage |
| `where`, `when` | the last one that did not: the place in the boot program, the time, and how far the start was |

Whoever wants an ordinary start next, for example an installer that has just repaired the player, writes eight zeros to `0x137da0`.

## Where it lies

In an empty place of the player's own boot program, which `tools/bootlogo.py` finds by its contents. `patched()` puts the net in and changes a
single word of the boot program: the one that leads from its first lines to its main part. All the rest is changed in memory, in each start.
It has to be said which of the two variants: without that nobody gets a net. `bare()` takes it out again. With its variables it takes 8,324 of
the 12,800 bytes that are free there. What runs beside USB recovery is copied to `0x300000`, which nothing that comes over USB can reach.

The words and the drawing are pictures, made by `tools/mknet.py` from the fonts of the system. The startup picture has nine sets of colors
(`os/src/startup.h`), and the net shows it in the chosen one. Without a good picture the display is black until the system shows its own.

## The two variants

| | without a number in memory | needs the startup picture |
|---|---|---|
| `net.bin` | the first start of a row | in nine colors, `bootlogo.startup()` |
| `net_quiet.bin` | the boot program goes on as if there was no net | as the boot program shows it, `bootlogo.picture()` |

The quiet one is for trying the net from the storage of a player: it only takes part in a start if a computer has left a number at `0x137da0`,
and without power that is gone. `tools/player.py try` leaves one before each start, so its trials are looked after, also those that [write to the
storage](store.md#only-with-the-safety-net). The two differ in three bytes, a version and where two branches lead. `tools/test_net.py` demands exactly that.

## What never changes

Others go by the first words of this program, and what they find may be of any version. **So its name, its place and the meaning of these
words stay as they are for ever:**

| In the boot record | In memory | |
|---|---|---|
| `0x1e00` | `0x110700` | `Nocturne net`, 12 characters |
| `0x1e0c` | `0x11070c` | its version. The highest bit is set in the quiet net, and only there |
| `0x1e10` | `0x110710` | the address that stands in the boot program now, instead of the next one |
| `0x1e14` | `0x110714` | where the boot program's main part begins |

- The installer knows by them what is on a player (`KIND` in `bootlogo.py`), and `bare()` puts the last one back.
- The system can see by the first two whether a net has looked after its start: they are still in memory when it begins, before it loads
  anything else there. Whatever could damage the tables of the storage, as writing to it may, needs a net, and the quiet one is none, but
  for a trial by a computer.

`tools/test_net.py` demands this from both variants: from the files, from a boot record with the net in it, and from the memory at the
beginning of the system.

## On a real player

`tools/try_net.py` runs the player's own boot program with the net from memory, as after switching on (`os/boot/cold.c`). Nothing is written
to the storage. Each stage says what the display should show and ends in USB recovery by itself; the last line says whether it was right.

```sh
python3 tools/try_net.py --quiet stands RECORD.bin    # the boot program stands still: does the timer end that?
python3 tools/try_net.py --quiet dead RECORD.bin      # the timer is dead: does the watchdog?
python3 tools/try_net.py --quiet failed RECORD.bin    # the words after three failed starts, compared point by point
python3 tools/try_net.py --quiet asked RECORD.bin     # and those after Play was held
python3 tools/try_net.py --quiet last RECORD.bin      # after six failed starts: do the first instructions lead to USB recovery?
python3 tools/try_net.py net RECORD.bin               # a whole start, up to the system
```

`RECORD.bin` is the player's second boot record. `try_net.py --help` tells the other stages.

What such a trial cannot show is how the net gets on when the player really starts with it. For that it has to be in the storage, first the
quiet one, and in the first copy only. Then the same tool restarts the player, and only leaves the notes for the start in memory:

```sh
python3 tools/try_net.py --stored --quiet own         # no number in memory: as if there was no net
python3 tools/try_net.py --stored --quiet net         # with a number: it looks after the start, and has to let it go on
python3 tools/try_net.py --stored --quiet failed      # and has to lead to USB recovery after three failed ones
python3 tools/try_net.py --stored --quiet asked
python3 tools/try_net.py --stored --quiet last
python3 tools/try_net.py --stored --quiet hard        # what is told to everybody: pull the cable out and hold Play
```

In the last one the player really hangs: a few instructions (`HANGS` in `tools/try_net.py`) let no interrupt through and feed the watchdog, so that
nothing but the chip itself can end that. After four minutes they stop, and the watchdog restarts the player. Before that they leave a
number in memory. So the tool can tell afterwards whether Play has ended it: then the memory was without power, or it is as it was and the
number is not there. It says as well what has switched the player on, and whether the net has seen that Play was still down.

## Tests

| | |
|---|---|
| `tools/test_net.py` | the first instructions, what a start is for, and how the net gets into a boot program and out again, with one that the test makes up |
| `tools/test_net.py ORIGINAL.lfi RECORD.bin` | a player's own boot program with the net on a model of the player (`tools/net_sim.py`): storage, display point by point, Play, cable, battery, watchdog; and the trials above |
| `make -C os arm-net arm-net-long` | the same bytes on an emulated Cortex-M4 with real interrupts, faults and restarts, around it a made-up boot program (`os/host/net_test.c`) |

With `--all` the second one goes through every combination of six kinds of storage, seven counts, five times that Play is down, cable, battery
and word: 1,680 states. Without it, a part of them by chance. Both files are the maker's and not part of this project.
