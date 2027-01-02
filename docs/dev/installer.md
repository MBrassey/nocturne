# The installer

- [Files](#files) · [What has to be known, and what may be anything](#what-has-to-be-known-and-what-may-be-anything) ·
  [The size of the system](#the-size-of-the-system) · [Order of work](#order-of-work) · [The boot area](#the-boot-area) ·
  [What the maker's programs ask for](#what-the-makers-programs-ask-for)
- [What the computer keeps](#what-the-computer-keeps) · [Nocturne's own files](#nocturnes-own-files) ·
  [Players that are not finished](#players-that-are-not-finished) · [The last sentences](#the-last-sentences) ·
  [The report about an unknown player](#the-report-about-an-unknown-player) · [Tests](#tests)
- What it does: [the front page](../../README.md#install-it). What the player itself does with all this: [Starting](start.md)

In the end every player has the same Nocturne, with its startup picture and the right time, whatever was on it before: the original system in
any version, an older Nocturne, or an installation that was broken off. `nocturne check` only looks, and says what `install` would do.

**Nothing of the maker's belongs in this repository or in a release.** What the installer needs of it, it takes out of the maker's own update
on the user's computer.

## Files

| `tools/` | |
|---|---|
| `nocturne.py` | the commands; updates of the installer itself. In a source tree that was never built it gets the newest release, and goes on with that |
| `flash.py` | the order of work: read, recognize, save, write, compare, finish |
| `parts.py` | takes the maker's USB loader and storage driver out of the maker's update |
| `usb.py` | USB without a library for Python |
| `image.py` | [the new firmware image](start.md#the-firmware-image); what a system on a player is |
| `copies.py` | what the computer keeps of the players |
| `report.py` | the text about a player that Nocturne does not know, or whose storage it cannot repair |
| `mend.py`, `tables.py`, `remedy.py`, `os/boot/mend.c` | the look at [the storage's tables](mend.md#before-an-installation) before anything is written, and [their repair](mend.md#putting-the-tables-in-order) |
| `screen.py`, `os/boot/panel.c`, `os/boot/watch.c` | the progress on the player, and calls with a time limit |
| `clock.py`, `kept.py` | the player's clock; settings in the order of the new version |
| `bootlogo.py`, `os/boot/page.c` | the boot program and [the startup picture](start.md#the-startup-picture) behind it |

## What has to be known, and what may be anything

| | Checked where | If it is different |
|---|---|---|
| Chip | `Loader.__init__`, by its number | refused |
| Storage | `Session.prepare`, by the 8 bytes of its name (`parts.CHIP`) | refused, with a report |
| Boot program | `bootlogo.starts()`, by the SHA-256 of all of it but the fields in `bootlogo.FILLED` | refused, with a report |
| Tables of the storage | `Job.look_at_tables()`, by what the next start would make of them | [put in order](mend.md#putting-the-tables-in-order). If nothing helps, refused, with a report, unless the player [is not finished](#broken-off-while-it-was-writing) |
| System | `image.kind()` | any will do, if it is complete |

What is installed is always built from the known original out of the maker's update, never from what is on the player. So the system on the
player may be any. The boot program has to be the known one: it calls `os/boot/stub.c`, which uses its function for reading the storage. The
fields in `FILLED` differ although the program is the same: its own sum, the size of the system, and what the factory has noted about the
storage chip. The sum is always checked, too. All else has to be equal, also the pins (`0x40`) and the chip's data (`0x80`): with other pins
our storage driver would talk to the wrong ones. The maker's packages for older players of this family do have other pins, so these are
refused.

With another boot program nothing is written, neither by `install` nor by `restore`: the player may need another driver and another system,
and nobody knows which. Its system is still read completely for the report, in the size that its own list of files tells. There are only
these exceptions, where something was begun already (`Job.plan()`):

- Nocturne is on the player, from an earlier version of the installer. It gets its system and keeps its startup picture.
- The list on the player is the one of the usual original system: `restore` completes it.
- A note on this computer says that a player with another boot program was left unfinished here.

The boot program is there twice, and the player starts from the second copy if the first one is bad. A copy that is not complete is no
reason to refuse: it is repaired with the other one. But if both are complete and not the same program, or want systems of different
sizes, the player counts as one with another boot program, and that place is not written in any case. If the first one has Nocturne's
picture, they were the same when that was written: then the second one is only damaged, and is repaired (`bootlogo.expected()`). The same goes
for a second one that has all words of the first one, some of them in other places. Its sum is right, but nobody makes such a program: it was
not kept as it was written, and the computer stopped before it saw that. A program
of Nocturne's own in one of them makes no difference: it is taken out before anything is compared (`bootlogo.makers()`). If neither copy
can be read, perhaps only the reading went wrong: each is read up to three times, and then the installer asks to try it once more. With
Nocturne on the player it does everything else first, and says that only the startup picture is not finished (`bootlogo.unsure()`).

## The size of the system

The boot program refuses an image that does not have exactly as many sectors as it has noted at offset 8. That is 51,901 with the usual
system, and up to 115,196 in other packages of the maker. `image.make(orig, sectors, came)` builds the same files in any size: what is too
much comes off the unused dictionary, what is missing is a file of zeros at the end (`NOCFILL.BIN`). The storage drivers have the same
number, at offset 8 as well: `flash.fitted()`.

Two players with the same Nocturne differ in the fields `image.OWN` of the header. Players that came with another version also differ in the
length of the dictionary and of the file of zeros, and in a note: a file `NOC` and 8 hexadecimal digits, the beginning of the SHA-256 of the
system they came with. The note goes from version to version (`image.came_with()`), so every computer sees that the usual original system is
not the right one for this player.

## Order of work

`connect()` leads to USB recovery, whatever runs on the player: the original system, or [Nocturne from 0.9.0 on](usb.md). With older versions
somebody has to choose it there.

1. The first 16 sectors: header and list of files. If the list tells a system of another size, or is not intact, the boot program is read
   now, as it says how large the system has to be, and the driver starts again with that size.
2. The whole system. One that is not known is read until it was the same twice, as nothing else can tell a bad read.
3. The boot program, if it has not been read yet. `Job.plan()` decides, still without having written anything.
4. The original system goes into a file, which is read again and compared; the same with the startup picture.
5. A look at the tables of the storage (`Job.look_at_tables()`). The driver that can write puts them in order when it starts, and with some
   of them [the player loses songs](mend.md#before-an-installation). So this comes before the first start of that driver, whatever it is
   needed for, and puts such tables [in order](mend.md#putting-the-tables-in-order) by itself. The look takes five seconds on a real player.
   Afterwards the tables stay in order: neither writing nor the restarts on the way change that.
6. The driver that can write. It has to find the same 16 sectors: another player may have been connected meanwhile. The copy on the disk is
   compared once more, and a note says that this player is not finished. **The first write comes after that.**
7. Write, read back and compare, up to three times; then the finishing command, and compare once more. The note goes.
8. What the player starts with, one copy at a time: [the boot area](#the-boot-area).
9. Settings and clock, and the restart. The new system finds what was chosen in the old one.

Before all that, `Job.mended()` looks at the tables if a note says that a player is not finished, or if the driver that can only read did not get to
the end of its start: [see below](#broken-off-while-it-was-writing).

`nocturne check` is 1 to 3 and 5 (`Job.examine()`), without the second reading, and then `Job.facts()`.

A player whose system is not complete does not start any more. So it is finished whatever its tables are like, and also if the look at them
fails; the person is told that songs can get lost. In the same way `Job.way_back()` comes before the look: first the player has to be able to
start.

## The boot area

The player takes the first copy of the boot program if the sum of that is right, else the second. If both are bad, it waits for the
computer. The sum covers the program, not the picture behind it. Everything else on the player has been read back and compared by then, so
this is the only place that could still leave it without a way to start.

In this version the installer puts no program of Nocturne's own there, only its picture. There is one, the [safety net](net.md), which is
still being tried: `bootlogo.patched(record, file)` puts it in, but only if it is said which file, and `bare(record)` takes it out. The
installer is ready for it, and all that follows about such a program holds as soon as it says so. The tests make one up.

`Job.wanted()` says what each copy is to be:

- With a program of Nocturne's own (`bootlogo.patched()`): the maker's program of this very player with that one in it, and the startup
  picture in all colors (`startup()`), or for the quiet one the same as without any.
- Without one, or if it finds no place, or if the player does not start with it: the maker's program, byte for byte, and the picture in
  the colors of the player's settings (`picture()`, `Found.theme`).
- When going back: the maker's program, byte for byte, and the picture that the player came with. One that is not Nocturne's is its own
  and stays; it is also the first choice for the other copy, before the one that this computer has kept. If the two differ only in a
  few bytes, a run was cut before it could see them, and the kept one is right (`bootlogo.damaged()`). `bootlogo.ours()` knows
  Nocturne's by the drawing, whatever version and colors it has.

The start takes the picture from the first copy, whichever copy the program is from:

| Program | `picture()`, or the maker's | `startup()` |
|---|---|---|
| the maker's, and with Nocturne's quiet one | right | noise |
| Nocturne's final one | the display stays dark until the system draws | right |

So both are written in one go, `bootlogo.goal()` refuses a pair that does not belong together, and one that is there already is repaired. A
first copy that gets a wrong sum on purpose has everything else from the second one, as that program starts then. If that one cannot be read
just then, nothing restarts the player, and the next run puts both right.

`bootlogo.next_step()` says what comes next:

1. The first copy, read back and compared. The second one still has a program that has run on this player, and takes over if the cable
   comes out meanwhile. If it has one of Nocturne's that is neither the one that the player runs with nor the new one, it gets the first of
   these before that: its sum alone does not tell whether it is whole. The second one comes first, too, if it lacks something, if only a part
   of its picture, and the first one is complete and has run. Otherwise a cut in the first one would leave no copy that the other could be made
   from. In that case (`ONE_LEFT`) the player works, but the installation ends with an error, and `nocturne check` says it as well.
2. If there is a program of Nocturne's in it that this player has not been seen starting with: settings and clock are handed over, and the
   player restarts (`Job.restart_to_check()`). It has started as soon as Nocturne, or the original system, is there on USB. That takes
   about ten seconds, or a minute more if its storage has to be put in order; the computer waits 150.
3. The second copy, read back and compared.

There is no check if only the picture is new, or if the program is already in the second copy: that one has run. A new first copy and an
old second one are nothing wrong. `nocturne check` says that Nocturne is on the player, and the next `nocturne install` goes on where this
one ended.

That program counts in the player's memory how many starts in a row came to nothing, and after six goes to USB recovery (`flash.COUNT`).
`end_loader()` clears this before every restart, or the first start after a repair would end there once more.

| After the restart | |
|---|---|
| The player is there and runs | the second copy |
| It waits in USB recovery | once more; after the second time it gets the maker's program back, and works with that |
| It does not come back | the run ends without a fault, as the cable may be out, and says what to do. The file `not-seen` stays |

A player that does not start with the first copy stays dark, and the second one is of no use, as the sum of the first is right. So
Nocturne's program has to have a way to USB recovery that always works: whoever pulls the cable out and holds Play for 40 seconds gets there. The next run finds
the player waiting and the file `not-seen`, and gives it the maker's program back before anything else, and above all without another
restart (`Job.way_back()`). Should its storage be out of order as well, the driver that can write
[puts that right first](mend.md#after-one-that-broke-off), and not a start of the player. If the player is running when it is connected, it
has started, and only the second copy is missing.

Once a player gets the maker's program back, it keeps that. The file `its-own-program` says so, from before the first byte of it is written, and
stays. So wherever this run or a later one breaks off, no installation from this computer gives the player Nocturne's program again, not even that of a
later version: with that the person would sit before a dark screen once more, and nobody would have asked for it. Each installation says in one sentence
that the player works with its own program, and that `nocturne install --startup` tries the other one. That is good for one try. If the player is seen
starting with it, the note is taken back; if not, it gets the maker's program again.

If the first copy cannot be read then, it may be that program. In that case the run ends there and asks to try it once more. Above all it writes no
system: with that begun, a player that stays dark could not even start once to put its storage in order.

### A copy that is not kept

The sum is all that the player asks for, and it is still right if words have changed places. So `Job.write_copy()` compares every byte, up
to three times. If the copy is not what was written even then, it gets a wrong sum on purpose (`bootlogo.spoiled()`), and the player takes
the other one. Before any restart `bootlogo.startable()` reads this place once more: the player has to start with something that is known
byte for byte, which is the new contents, those of the other copy, or what was there before if it has run. A single reading proves nothing
but that: anything else counts only if it was read twice the same (`bootlogo.content()`), and if there is no such answer, nothing restarts.

A copy that only cannot be read is not a damaged one. If the player has not been seen starting with a program of Nocturne's in the first
copy, the second one may be all that still starts it. So it is not written then, not even to repair it: `Job.way_back()` begins with the
first one, and an installation ends with the advice to try it once more.

If not even the wrong sum is kept in the first copy, nothing may restart the player: not the end of this run, and not the next one. For that
a mark goes into the player's memory before the first byte is written (`flash.HELD`, `Loader.hold()`), so any computer finds it. A loader
that starts anew clears it. The next run sees the mark, and that the driver for this copy is still there (`flash.waits()`). It uses the loader
as it is, and before anything else writes into the first copy what is in the second (`Job.settle()`). The second copy needs no such care, as
the first one is right while it is written.

The loader waits like that only as long as the cable is in and the computer awake. Without them it restarts the player, or stands still for good.
So the person is told that the player waits, and to leave it alone (`WAITS`), only if it is there at that moment. Otherwise it is
`BROKE_OFF`: put the cable in again, run the same command, and if the screen stays dark, hold Play without the cable.

From the first write there until the restart nothing is drawn, as the player would hang (`Loader.written`). Ctrl-C and the like wait until
it is certain what the player would start with (`undisturbed()`).

`NOCTURNE_PREFLIGHT=PROGRAM nocturne install` is for developers who can start both copies in an emulator with the programs of the maker that
come before them; these are not in this repository. PROGRAM gets the names of three files: both copies as they have just been read, and
Nocturne's own program if this command puts one there. Its last line has to begin with YES or NO. It is asked once before the first write, so
that a mistake in it does no harm, and then before every restart. After a NO the copy gets a wrong sum, too.

### A program that is being tried

As long as `bootlogo.RELEASED` is False, `nocturne install` puts no program of Nocturne's own on a player, and leaves one that is there as it
is, with its picture. Only `nocturne install --net quiet` or `--net final` puts one on (`bootlogo.NETS`), and only into the first copy; the
second one keeps the maker's. The player has to be seen starting with it, and gets the maker's back if it does not, as always. `nocturne
restore` takes it out again. With True, every installation puts the final one into both copies.

## What the maker's programs ask for

- The finishing command makes the driver check the firmware, and erase the boot records if it is bad: it may only be sent after everything was
  read back as right.
- The driver now and then never finishes its start. `watch.c` calls it with a time limit; the computer then keeps a report
  (`tools/player.py hung`), restarts the player into USB recovery and tries again. The limit is a minute (`PATIENT`): at its start the
  driver makes the tables that the original system has not made yet, which took 13 seconds for 11 of them in a model of the storage, and
  there may be more. After 12 seconds the computer says what the player is doing. If the driver that can only read has not come to its end
  within the minute, the installer looks at the tables [without it](mend.md#after-one-that-broke-off), and the player gets one usual start,
  which puts nearly everything in order that this driver cannot. If that does not help, the driver that can write has its turn. A storage
  that does not answer three times is given up (`ENOUGH`), and only then the person is asked to restart the player by hand. The chip check
  has no such work, and gets 12 seconds.
- From the first request to write the system until the finishing command the tables of the first chip say that they are being changed. The driver that
  can only read waits for ever then. The one that can write, and the player's own start, make them anew:
  [Broken off while it was writing](#broken-off-while-it-was-writing).
- `panel.c` draws the pictures that `screen.py` sends, and hands the pins that the display shares with the storage chip back as they were.
- The loader feeds the watchdog by reading its register, changing it and writing it back. A program called from its USB interrupt can come in
  between, and what it changed there is lost (measured: one time in five). So `screen.guard()` asks until the change has stayed, and
  `screen.restart()` calls a program that never returns instead of ending the loader.
- A restarted player is away for less than a second. `gone()` knows it by its new number on the bus, so a busy computer cannot miss it.
- At the end the player gets the computer's time, and its settings in the order of the new version. Only the player's own processor reaches
  those registers, so `panel.bin` reads and writes them.

## What the computer keeps

In `~/.local/share/nocturne/player` (`tools/copies.py`). Files with digits in their name are only used if these are right.

| File | |
|---|---|
| `original-<12 digits>.lfi` | a complete original system; the digits are the beginning of its SHA-256 |
| `startup-original.pic` | the usual startup picture of the maker |
| `startup-<8>-<12>.pic` | another one: the system that its player came with, and its own SHA-256 |
| `boot-<12>.bin` | the program that starts a player, with the storage's notes in it, before anything of it is written. Nothing uses this file: it is for a repair by hand, should both copies on the player ever be lost |
| `job-<number>.json` | a player that is not finished: its first sector, the size of its system, what it came with, and whether its boot program is the known one |
| `no-screen` | so many runs in a row broke off with progress on the player's screen; after two it stays dark |
| `its-own-program` | the players that were not seen starting with Nocturne's startup program, and work with the one that they came with: the first sector of the system of each |
| `not-seen` | nobody knows whether a player starts with what is on it: it has got a startup program of Nocturne's and was not seen running since then, or it was restarted for the sake of its storage and did not come back by itself. If its first copy cannot be read then, that counts as Nocturne's program |

## Nocturne's own files

Whatever is not whole on this computer must not get onto a player. So `tools/pack.sh` puts `files.sum` into the package: the SHA-256 of every
file in it, and in the last line that of the list itself. `make -C os all` makes `os/files.sum` last of all, about everything that gets onto a player
or runs there. `nocturne.py` compares the files with their list (`damaged()`)

- when it has unpacked a new version, before that one takes the place of the old one;
- at the beginning of `install`, `restore`, `check` and `start`, before it looks for a player (`complete()`).

If one of them is missing or different, or if the list is, nothing is done to a player, and the person is told how to get Nocturne once more. With
the internet `nocturne install` does that by itself, also if it is the same version. So it makes no difference whether the disk was
full, the computer went off, a build was broken off, or something has changed the file since.

The rest has its sums elsewhere: the download in `SHA256SUMS` of the release, the maker's programs and system in `parts.py`, and what the computer
keeps of a player in the names of the files. A system that is put together has a sum for each of its files, and every byte that was
written to a player is read back and compared.

## Players that are not finished

The first request that is written holds the header and the list of files. So the list tells nearly always what has been begun, even if the
files behind it are not complete: each of them has its sum there (`image.whose()`).

| The list on the player | `install` | `restore` |
|---|---|---|
| the usual original, complete or not | goes on | the same from the kit, with the player's own fields |
| Nocturne without a note in it | goes on | the same |
| Nocturne with a note, or another version that is not complete | goes on | from the copy, if it is on this computer; else it says where to go |
| not intact, but there is a `job-*.json` that fits | goes on | as above |
| not intact, and nothing here fits | refused: go on where it was begun, or restore first | the usual original in the right size |

This is for players with the known boot program. A `job-*.json` is only used for a player that is not complete. It fits if the first sector
(if it can still be read), the size, what the player came with, and whether its boot program is the known one do not contradict it; the latest
one that fits is taken. Players that were bought together may have the same fields of their own, so a note cannot always tell two of them
apart: finish one before you begin the next. A note that is left over, because the cable came off before anything had arrived, does no harm.

All sums can be right although something is damaged: two wrong bits in the same file may cancel each other out. So if this computer has kept
a system with the same list, the one on the player has to be the same byte for byte, or it counts as not complete (`Job.origin()`).

### Broken off while it was writing

The tables in the first chip say from the first request to write until the finishing command that they are being changed. With such tables
`read.bin` never gets to the end of its start. Nothing changes that as long as only the maker's loader runs there: it goes on waiting if
the computer's program has ended, and a restart into USB recovery passes by the boot program. (If the cable comes off, the loader restarts
the player, or stands still until somebody holds Play. The start after that puts the tables in order.)

What helps is one usual start. The boot program finds such tables and makes all of them anew, which is 20 pages in the first chip. If the
storage was in order, nothing gets lost with that. Then it starts the system, or goes to USB recovery by itself if that is not complete. So
`Job.mended()` has `tools/mend.py` look at the tables [without the maker's driver](mend.md#after-one-that-broke-off), and if they are like
that, it restarts the player in the usual way and connects again. The computer writes nothing for this. With a note on this computer every
connection begins with that look. On another one it comes after the first minute in which `read.bin` did not answer. Then the player gets that
start whatever the tables say, unless something would be lost: then they are [put in order from here](mend.md#putting-the-tables-in-order). `write.bin`
makes the tables anew as well when it starts. It does that for a player that may not start with [what is in its first copy](#the-boot-area),
and if the usual start did not help.

A computer that has never seen this player cannot know that it stays dark with Nocturne's startup program, for instance if another computer has put
that there. It finds out with the first restart. So before each one a note is kept (`Job.away()`, and `Session.note()` if a driver did not
answer), until the player has come back by itself, which is before the person is asked to do anything. Without a whole system it goes to USB
recovery, and that is as good: it says nothing against the startup program. If it does not come back, the command ends with what a person can do,
which is to hold Play for 40 seconds, and the next run counts on no start any more.

The driver takes an empty block of 8 MB for each block of the system when the first request for it comes, and does not copy the old contents. So the
system is not complete any more after the very first request, even if the new one is the same, until the last one has arrived.

A player that was broken off has to be finished even if its storage cannot be repaired: it does not start any more. The person is told that some songs
may be lost, but that must not end the installation. Only tables that the boot program itself would never get past are refused in any case. A
computer without a note refuses all that cannot be repaired, as nobody knows there what has happened, and `nocturne check` writes nothing.

## The last sentences

`Job.closing()` says how the player is and what to do, whatever has ended the command. It says only what is certain:

| What is known | What it says |
|---|---|
| the system was read, or compared after writing, and is complete (`Job.whole`) | the player works as before |
| it was read, and is not complete | it cannot start; leave it connected, and run the same command again |
| it was not read, but the tables were being changed | perhaps it is not complete, and cannot start; the same |
| nothing was read, and a note is here | an installation is not finished; if that was on this player, the same |
| it was restarted, and no player is there any more | if its screen stays dark, it may not start with what is on it: pull the cable out, hold Play for 40 seconds, connect it, and run the same command |
| nothing at all | connect the player, and run the same command again |

It never says that nothing was written to the player: an earlier run may have done that, also one on another computer. And holding Play for 30 seconds
is the last resort. It is asked for if the player does not answer at all, if it did not get any further several times, and besides if the screen of
a player stays dark that should work.

## The report about an unknown player

`report.py` writes a file **Unknown player** with the date into the folder `Nocturne` in the user's documents. In it are the answer of the
chip check, the header fields of both copies of the boot program with its pins, the sums of its sectors, and the list of files with their
sums. No contents, and none of the fields that belong to the single player.

A player whose storage cannot be repaired gets the same kind of file, called **Damaged storage**. It has all that `mend.told()` says of the tables.

With the first one can see whether only the system is another one or the pins, too, and compare with the packages of the maker. Before such a player
is added to `bootlogo.KNOWN`, its pins and its storage have to be understood: they are in the storage drivers as well (`parts.assemble()`).

## Tests

| | |
|---|---|
| `flash` | a single installation on a made-up player, interrupted at every step; storages whose tables are not in order; every end of a command after something was written, see below |
| `kinds` | players of about 50 kinds, see below |
| `startup` | the boot area, see below |
| `panel`, `page`, `arm` | the installer's programs on the player, and their time limit |
| `boot` | the real boot record: it accepts an image in the size that it was made for, and only that |
| `mend` | the look at the storage's tables, [on a model of the storage](mend.md#tests) |

`tools/test_kinds.py` makes players of about 50 kinds: new, with other versions of the original system (larger, smaller), with older and newer
versions of Nocturne, broken off at different moments while installing or going back, by the cable or the computer, brought to another
computer, with another startup picture or a half written one, without settings, with those of any version, and with nonsense in their place.
Each is looked at, which must not change a byte on the player or the computer; then Nocturne is installed, by computers that speak different
languages, and compared byte for byte with what every other player has: the system in both places, both startup pictures, the clock, the
settings. Then each goes back to what it came with. It also tries unknown players of every size, also damaged ones, players whose two boot
programs are not the same, several computers, a copy that is damaged later, damage on the player and readings that are wrong though all sums
are right, and players with other versions interrupted at every Nth step.

`tools/test_startup.py` is about the boot area. The rules of `next_step()` are tried with everything that the two copies can hold, every
goal, and every way in which a step can end: there has to be a way back in each of these states. Then players are installed that lose the
cable at the restart, that do not start with the new program, or that are exchanged for another one at that moment, and the run is broken
off at every write and at many places in between. The made-up player insists at every write that the other copy is complete and has a
program that has already run on it. If it starts with a copy whose sum is right and whose contents are not, it never starts again. Its
storage can exchange two words at every write, or stop taking anything after so many writes. The program itself is made up, too. Players
with random trouble that once ended in a wrong way are tried in every run (`FOUND`).

`tools/test_flash.py` also looks at every line that the installer says (`true()` in `rehearse()`). Once a request to write the system has gone out,
none may say that nothing was written, and none may say that the player is as before or its system complete until it is. One check breaks off
an installation at its first request, the second, one in the middle, the last, or before the finishing command: the cable comes off and the player
restarts or waits, or the computer stops. Then comes `install`, `restore` or `check` on the same computer or on another one, and is cut anywhere, too, or
ends for another reason: two players, no access, a full disk, a storage that does not answer, and so on. Its last sentences have to be
right, and the command after that has to finish the job.

In these tests and in `tools/test_flash.py` the made-up systems are small, and Nocturne's files in them are cut to their first sectors. What
is in them makes no difference to the installer, and an installation takes a few hundredths of a second, so there is time for all the
interruptions. With `test_kinds.py`, `--versions FOLDER` uses released versions of Nocturne as the older ones, and `--parts FOLDER` the real
firmware with the whole files.

`tools/test_install.py dist` plays through what a new computer does, with every shell it finds, without internet or player. It also checks
that a package has every file that the installer needs, and damages each file of it in six ways: no command may go on to a player then.
