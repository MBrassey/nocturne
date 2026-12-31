# The storage's tables, seen from outside

For developers. When the tables of the built-in storage are damaged in a certain way, the player's boot program waits for ever, and so do the
maker's storage drivers that the installer uses: see [what can still go wrong](store.md#what-can-still-go-wrong). `tools/mend.py` looks at
the chips without any of them. So far it only reads.

    tools/mend.py --look [--dark]     reads the tables, keeps them in a file, reads them again, and says what they are like
    tools/mend.py --show FILE         says the same of such a file
    tools/mend.py --check             only looks for what an installation looks for before it writes

- [How a page is read](#how-a-page-is-read) · [What is read](#what-is-read) · [What it says](#what-it-says)
- [Before an installation](#before-an-installation) · [Tests](#tests)
- What the tables are: [Writing the built-in storage](store.md#its-tables). How the installer talks to a player: [Installing](installer.md)

## How a page is read

The player is in USB recovery with the maker's USB loader, as for an installation. The maker's reading driver is loaded as well, but a few bytes of
it are changed in memory: it only switches the chips on, finds out what they are like, and goes straight to its end. Looking at the
tables is what it can wait for ever in, and it never comes to that.

Then `os/boot/mend.c` takes its place. It knows nothing of tables: the computer gives it an order (which chip, which page, how far to the
next one, how many, and how many KB of each), and it answers with the pages. For each page that is

| | |
|---|---|
| state | good, empty, or it cannot be read |
| tries | how many more it took, each with other levels in the chip, up to seven |
| fixed | how many bits were wrong in the worst KB, and were corrected |
| eight bytes | what the page says of itself |
| data | as many KB as were asked for, up to 16 |

The controller is asked in the same order in which the maker's driver asks it, and a page that needs another try gets it in the same way, each KB by
itself. Its clock is always the slow one, from the crystal: that is what the maker's driver has during its start, and later for another try of a page.
But every wait has an end, and the answer says which one it was. Besides, each order runs with the [time limit](installer.md) of all the
maker's programs, and the watchdog restarts a player that hangs, into USB recovery. **There is no order to write or to empty anything.**

The first three blocks of the first chip hold the boot program. They are written in another way, and nobody reads them here.

## What is read

Some 30,000 of the 4 million pages, and then all of them once more. Together that takes about a minute.

- what the first two pages of each block say of themselves. By that the boot program knows what a block is, and which ones are bad;
- the first KB of every page in the blocks that say they hold a table;
- what the pages of each log say of themselves, but nothing of their data;
- whatever else is needed to say what the boot program would do.

All of it goes into a file, `~/.local/share/nocturne/player/tables-<date>.zip`: no songs, but it is about this one player, so it is not for others.

## What it says

`tools/tables.py` does on paper what the boot program does with the tables when the player starts. It asks for pages, from a player or from a
file, and the answer is a list of steps: which blocks would be emptied, copied, and written. From that follows for each chip

- which tables there are, in which block and page, and what is wrong with those that do not count;
- whether the boot program takes them as they are, makes them anew, or waits for ever, and why;
- what would be lost if it made them anew, piece by piece (8 MB each);
- what cannot be, although the boot program does not notice it: a block that is said to be two things, an empty one that is not empty, one
  that does not exist;
- how many more blocks may become bad before the disk gets smaller.

The last line says whether anything is wrong. If the boot program takes the tables of all chips as they are, the player starts again. Otherwise it
stays in USB recovery, because the start would change them.

## Before an installation

The maker's driver that can write puts the tables in order when it starts, just as the boot program does. With one kind of storage both lose a piece
of the disk, 8 MB, and the original system can leave such a storage behind: when it stops saving just before the end of a block.

A log that has no room for one more page and its own table is ended when the player starts. If the tables count as they are, the part of the
map that changes with that is written to an address that was never set. So the map in the storage goes on naming the old block, which is empty by then. The
block with all the pages is in no table, and the next time that the tables are made anew, it is emptied as well.

So `check()` in `tools/mend.py` looks before the installer starts that driver, in the session that is there, and returns the one to go on with. It
reads the tables as they are, and finds out how far each log goes: some 1,600 pages in 200 orders. **Every log of the disk with something in its
last page counts, and one with something in the last but one, unless that is its own table**, wherever it stands in the list: one that is not
the last there may be the last after the installation. Logs of the system never end like that. If the tables of a chip do not count, the next
start makes them anew: then `check()` reads what every block says of itself, and finds out whether anything is lost with that. A list with
something in it that cannot be counts as well.

If nothing is in danger, the reading driver starts again and the installation goes on. One look is enough: neither the driver's start nor writing the
system brings a log of the disk to its end. Otherwise the installation ends before anything is written. All tables are read, and what is wrong
with them goes into the text file for whoever can help.

A block in the list of empty ones that is not empty is a danger: the driver would write into it. There are three exceptions, all from Nocturne's own
[storage part](store.md):

- **A worn block that cannot be emptied any more** stays in that list, and is said to have been emptied 0x7ffd times or more. The boot program and the
  driver take the block that was emptied least often, so never this one. It is no danger. Without this exception one worn block would stop
  every later installation.
- **Places with a block that does not exist**, used 0x7fff times: they make up for the ones that are missing in a chip with many bad blocks. With fewer
  than 26 logs and empty blocks in its list, the boot program makes all tables of the chip anew at every start.
- **What was only begun** when the power went away: a copy, whose block still counts as empty, or a block in the place of another one that lacks its last
  two pages, which only the old one has. The next start that writes puts both in order. If that is all there is, nobody needs a file. The installation
  ends with the advice to switch the player on once and to try again.

With a log that is in order, full, and the last one in the list, not even the reading driver starts.

### After one that broke off

From the first request to write the system until the finishing command the list of the first chip and its list of the system's blocks have a mark:
somebody is changing them. The next start makes all tables of the chip anew then, from what each block says of itself. The boot program
and the driver that can write do that, with 20 pages. The driver that can only read cannot, and waits for ever: the installer needs that one
before all others.

`mended()` takes the place of a new session then. It switches the chips on, looks at the tables as above, and

| Tables | |
|---|---|
| are not being changed, and the driver was not tried yet | the driver starts, in the same session |
| are being changed, and nothing gets lost when they are made anew | the player restarts in the usual way, so its own boot program does it. Then the installer connects again |
| are not being changed, but the driver has waited for ever, and nothing would get lost | the same. That helps with nearly everything that was only begun when the power went away |
| something would get lost | the same if this computer has left a player unfinished: that one does not start any more, so it has to be finished. Else refused, as above |
| the boot program would never get past them | refused |

What was only begun does not count here: the start puts that in order as well. If the chips do not answer the look, nobody knows more than before,
and it goes on as if nothing was wrong.

## Tests

`tools/test_mend.py`, with the model of the chips that is described [there](store.md#tests). Without anything of the maker's: `mend.bin` reads made-up
pages, also weak ones and some that cannot be read, never tells the chips anything but to read, leaves the pins as they were, and says what is
wrong when the storage does not answer. With the player's own boot program and driver: the whole of
`--look` on a storage in use and on damaged ones, with the cable coming off in between. Nothing may be written, ever. And whole installations, each with the
logs in other states: the look before it, the driver that writes, the system in and out again, then two starts of the boot program. Either it ends before
anything is written, or everything is still on the disk. And installations that break off after their first request to write, somewhere, and after the
last one: the reading driver has to wait for ever, one start of the boot program has to put that right, and everything has to be there afterwards.
