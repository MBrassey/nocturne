# The storage's tables, seen from outside

For developers. When the tables of the built-in storage are damaged in a certain way, the player's boot program waits for ever, and so do the
maker's storage drivers that the installer uses: see [what can still go wrong](store.md#what-can-still-go-wrong). `tools/mend.py` looks at
the chips without any of them, and puts the tables in order.

    tools/mend.py --look [--dark]     reads the tables, keeps them in a file, reads them again, and says what they are like
    tools/mend.py --show FILE         says the same of such a file
    tools/mend.py --check             only looks for what an installation looks for before it writes
    tools/mend.py --repair [--dark]   reads them as --look does, and puts them in order if they are not

- [How a page is read](#how-a-page-is-read) · [What is read](#what-is-read) · [What it says](#what-it-says)
- [Before an installation](#before-an-installation) · [Putting the tables in order](#putting-the-tables-in-order)
- [On a real player](#on-a-real-player) · [Tests](#tests)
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
maker's programs, and the watchdog restarts a player that hangs, into USB recovery. **`mend.bin` has no order to write or to empty anything.**
Only `mend_write.bin` has, made from the same file: see [what the player refuses](#what-the-player-refuses).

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
- a log whose first page cannot be read any more, and blocks with songs that no table names;
- how many more blocks may become bad before the disk gets smaller;
- which pages are hard to read, with 36 or more wrong bits in a kilobyte, or only with another try: where they are, whose they are, and whether something
  newer has taken their place.

The last page of a block that is not full yet is always a weak one, as the page that shares its cells is still missing. That is no reason to do anything: on the
one player that was measured, the newest table of a log had 37 to 40 wrong bits in five looks within a day. When the next page is written, it gets better. And if a table of a log cannot be read any more, it is [made again](store.md#a-table-that-is-lost) from what the pages say. A page of
songs that is weak and not the last one in its block should be written once more: copy that file to the player again. But the look reads only
the first page or two of such blocks, not all songs.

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
system brings a log of the disk to its end. Otherwise the tables are [put in order](#putting-the-tables-in-order) first, without that driver, and
there is another look. A page that can only be read now and then may have looked right in between, so there are up to three repairs. If there still
is something then, the installation ends, and what is wrong goes into the text file for whoever can help.
`nocturne check` writes nothing: it only says that a repair is needed.

A log with more than three pages that cannot be read was just being emptied, and [hides the good pages](#what-is-emptied-and-when) of its piece of the
disk. It is a danger as well: the next merge would keep what is wrong. Nothing tells which of its pages were good, so the repair
[refuses it](#what-it-does-so-far), and the installation ends before anything is written. Of each log some 16 to 32 pages are read for that, and all of
them only if one of those cannot be read.

A block in the list of empty ones that is not empty is a danger: the driver would write into it. There are three exceptions, all from Nocturne's own
[storage part](store.md):

- **A worn block that cannot be emptied any more** stays in that list, and is said to have been emptied 0x7ffd times or more. The boot program and the
  driver take the block that was emptied least often, so never this one. It is no danger. Without this exception one worn block would stop
  every later installation. One good block has 0x7ffd there, too: Nocturne keeps it for its tables.
- **Places with a block that does not exist**, used 0x7fff times: they make up for the ones that are missing in a chip with many bad blocks. With fewer
  than 26 logs and empty blocks in its list, the boot program makes all tables of the chip anew at every start.
- **What was only begun** when the power went away: a copy, whose block still counts as empty, or a block in the place of another one that lacks its last
  two pages, which only the old one has. The next start that writes puts both in order. If that is all there is, the player restarts in the usual
  way, and the installer connects again. Only if that does not help, the computer does it.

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
| something would get lost, or the boot program would never get past them | the computer [puts them in order](#putting-the-tables-in-order). Then the driver starts, in the same session |
| nothing would get lost, but a usual start did not help, or the player may not start with [what is in its first copy](installer.md#the-boot-area) | the driver that can write puts them in order: it does that when it starts, just as the boot program does. Then the one that can only read follows, in the same session |

A player that may not start gets the maker's program back into its first copy before any restart. If nothing helps, the installation ends with a
report. Only a player that this computer has left unfinished goes on all the same, whatever gets lost: it does not start any more. `nocturne check`
never does more than the usual start. If the boot program would never get past the tables, or lose something, `check` only says that an installation
puts that in order. The player stays in USB recovery then.

What was only begun does not count here: the start puts that in order as well. If the chips do not answer the look, nobody knows more than before,
and it goes on as if nothing was wrong.

## Putting the tables in order

An installation does it by itself if its look finds a danger. `--repair` does it without one, and also brings back songs that the player does not
find any more. First all tables are read, kept in a file, and read again, as with `--look`. If a page does not say the same twice, nothing is
changed. A page that can only be read now and then counts as one that cannot be read.

The computer decides everything, in `tools/remedy.py`, and before anything is written:

1. **What is on the disk.** If the tables count, they say it. There are four exceptions: the map names an empty block, and a block that no table names
   has pages of that piece; a finished copy has more than what the map names, which was just being emptied; the block that the map names lacks its last
   pages, and either [the one before it](#a-block-that-its-log-has-just-become) still has them, or a finished copy of both; or the list lacks a log with up
   to 16 pages, the first ones that were saved for that piece when the power went away. If the tables do not count, it is what the pages say of themselves.
2. **Plans**, the smallest first. Each is tried on paper: its steps, then what the boot program makes of the chip in the next start, then what it
   would make of it if it had to make all tables anew one day. A plan that loses a page, leaves one of the dangers above or makes the disk smaller
   is no plan. Nor is one with songs left in a block that no table names. The boot program does not mind that, but Nocturne's own driver only reads
   then, as it cannot know whether they are newer than the others.
3. **The steps** of the first plan that gets through. Each page is read back.
4. If that plan leaves something to the boot program, the maker's driver does it now: it starts once, from memory, with a time limit.
5. Everything is looked at again, all chips. If something is left, it begins once more with what it has learned: a block that did not take a page twice
   is worn. Once can be the fault of [a page that the power went away with](#pages-that-the-power-went-away-with). After 16 rounds it gives up.

| Plan | |
|---|---|
| nothing | the boot program has something to do, and does it right by itself |
| a page or two behind the list, or behind parts of the map as well | they say that the table is being changed. So the table does not count any more, and the boot program makes it anew from what the pages say. That puts aside what is newest and wrong |
| another list | with a mark at empty blocks that cannot be emptied, so that nobody takes them |
| all by hand | whatever the boot program would lose something with, or stand still. The tables are the ones it would make, but in blocks that take them |

If no plan gets through without a loss, it says how many MB of songs would get lost, and asks. Only a yes counts.

### What it does so far

Only a part of all this is used. `ONLY_CUT` in `tools/remedy.py` lets only those plans through that a save needs which was cut off, or a start: pages of a
log, a new log, a merge, a change of the list or of the map, or all tables that were just being made anew. Everything else is refused before
anything is written, and `beyond()` says why:

- a worn block: one that was put aside, or one that is marked as bad and in use all the same. The good block that Nocturne keeps for its
  tables does not count, although the list says 0x7ffd of it as well;
- a table that is missing, or has nonsense in it. In one that was just being written the page before the last one is right. One table of a chip may be
  missing if nothing else is odd: when its block is full, the boot program empties it and begins there anew. One that has only its first page does not
  count as missing. [Pages share their cells](store.md#what-can-still-go-wrong), so a table can also be damaged with the one that was just being written after
  it. Then neither can be read, and that is one that is missing, too. In the middle of a merge, with a piece of the disk in two blocks, it is refused;
- a log whose first page cannot be read, but others can. That one can be damaged in the same way, with one of the next few pages of a new log. The boot
  program knows a log by its first page only when it makes all tables anew, and this page may say anything now. As long as a table names the log nothing is
  lost. If the tables were made anew since, none does, and what was there before is read without an error: these are songs that no table names;
- a log with many pages that cannot be read. It was just being emptied, and [hides what is right](#what-is-emptied-and-when). Up to three are no
  reason: the power takes those along when it goes away while a page is written;
- a log without room, old songs with pages that nobody else has, and songs that no table names, unless they are the first pages of a new log;
- a plan that would copy songs, mark a block as bad, or lose anything, now or one day. There are two exceptions, each for one block at a time. The second
  page of a block also says whether it is a bad one. If the power goes away with that page while a log is new, the block can look like a bad one, and nobody
  would find the log again once all tables were made anew. So it goes into another block, with the rest of that piece of the disk. The same is done
  if it went away with one of the last pages of a [block that its log has just become](#a-block-that-its-log-has-just-become).

One thing looks like nonsense and is none. A start that makes all tables of a chip anew writes the map first, and the list last. It also gives an empty block to
each piece of the disk that has none. If it is cut off in between, the old list still calls these blocks empty.

That goes for `--repair` and for an installation, which then ends as if nothing helped. One thing cannot be seen before: that a block takes nothing
any more. It shows when the maker's driver or the computer writes there. Then it ends as well, and no song is lost. But the boot program may wait for such
a block for ever, as it may at any start.

### Logs without room

The boot program would end such a log, and lose it: see above. So that is done before, without it. The log and the block that it belongs to are put
together in an empty block, in this order:

1. a list that does not call that block empty any more
2. all pages of the new block. It says that it is as old as the block that it replaces. So the log still belongs on top of it, and whenever the
   power goes away, nothing is lost and nothing old comes back
3. a page behind the part of the map, and one behind the list, that say that both are being changed. Then the part with the new block, and the list
   without the log. It calls the two old blocks empty, with the mark that they still have to be emptied. So the map never names a block that
   the list calls empty, and the driver never writes into one with songs
4. the old block is emptied, then the log, and the list says so.

The tables count all the time but for the moment in which these two are written. If the power goes away in that moment, the next start makes all of them
anew. When that would lose something as it is now, for instance because of a [worn block with old songs](#worn-blocks), the first of these steps is left
out: no table is written before the copy is there. Its block still counts as empty then, but it is the one that the boot program would take last.

The same is done with a log that does not say that it is one newer than its block. The tables know that the two belong together. But when they are made anew,
the boot program goes by what the pages say, and would put the log aside.

### A block that its log has just become

When a long file is saved, all pages of a log come into their own places. Then nothing has to be put together: Nocturne's
[storage part](store.md) lets the map name that block as soon as only its last eight pages are missing, and writes these behind the others. The old block is
emptied after that. If the power goes away before the last page, the new block lacks some that only the old one has. As long as at least two are
missing, the player's next start makes it a log again, and nothing is lost. With one page less room it would be a log that the boot program loses.
So for this one the order is another one:

1. both are put together in an empty block, the one that the boot program would take last. No table is touched before that: the next start could make
   all of them anew
2. the old block is emptied, then the new one that lacks a page. From the first page of the copy to its last one all tables say what they said
3. now the part of the map names the copy, and the list calls the two others empty.

If the power goes away in between, the copy either lacks pages, and is only begun, or has all, and counts. Nocturne's own start goes by the same.

### Whose lists these are

Nocturne signs the lists that it writes, in the place of a log that nobody ever uses. In a storage that it has written to last its start puts everything in order by
itself. In any other it first looks for blocks with songs that no table names, and if it finds one it does not save anything. The computer leaves that
place empty in every list. So after a repair the start looks at everything once more, with other code than this.

### Pages that the power went away with

What the chips do then was measured: [the model](store.md#tests) does the same with `CHIPS=real`. Three things matter here. A page that was broken off early
looks empty, and loses what is written there next, perhaps not at once but some pages later. Two pages share their cells, mostly with five others in
between, so an older one can be lost with it. And a block whose emptying was broken off late looks empty, too, and loses nearly everything.
Nobody can see any of that. So:

- **Right before its first page a block is emptied**, by `mend_write.bin` itself and in the same order, whatever the block looks like. It reads some
  of the pages to see whether they are empty. Blocks for the tables that the boot program is going to begin are emptied before it starts.
- **Behind a table that was there comes no other one directly.** The next page may be such a one. If it is a mark, which says that the table is being
  changed, it does not matter whether anybody can read that: some page is there, and it is not right. So it gets a mark first, and the page for the next
  table gets one as well if it would be the first one to be written. Only what this same repair has written just before is known to be good.
- The second page of a block also says whether it is a bad one, and the seventh one shares its cells. If one of these two would come next, the block is emptied
  instead, and the table begins there anew. That is done with one table of a chip at most, and only if none is missing. With two of them gone nobody
  could tell it from a storage with something else wrong, if the power went away just then.

### What is emptied, and when

**Nothing with songs is emptied before tables count that name something else in its place.** If they do not count, copies that were only begun and what
finished ones have replaced stay as they are until the new tables are there, and are emptied after that. The list calls them empty meanwhile, with the
mark that it still has to be done.

While the tables do not count, the boot program still believes each part of the map that is right in itself, also if the block that it names has just been
emptied. Then it takes the block that has the songs for something old, and empties that one as well. So if there is no empty block but those with the old
copies, and they have to go first, no part of the map may count any more.

A block that was being emptied when the power went away can go on saying which piece of the disk it has, although nobody can read it any more. The
boot program goes by what it says, so it can prefer that one to the right one. For the repair there is nothing in it, whoever names it, unless a
table that counts does, and it is the first one to be emptied.

Such a block can also look like a log: it only has to say that it is one newer than the block with the songs. An old log that the power went away with
always says that. The boot program and the maker's driver take the place that each page of a log says, whether it can be read or not, and whatever else it says.
So the good pages of the block behind it cannot be reached any more, although all of them are there. No plan leaves a block with pages that cannot be read
to them if it did not belong to that piece before.

An old version of a piece of the disk can have pages that the newer one lacks. The player would not empty it, and nobody has to: it stays as it is, and is
treated like a [worn block](#worn-blocks). A copy that was only begun looks a little like that if the block that is copied has few pages: the maker's
driver also writes those that are not there, with every bit set, as in an empty one. Nothing is in these, so they do not count.

### Worn blocks

A block that does not take a table gets one page that says that it holds a piece of the disk that does not exist. The boot program counts it as a
good block then, nobody uses it, and the disk stays as large as it is. If it does not even take that, it is marked as bad with zeros, as all
programs of the maker understand it, in its first page, or else in its second one. But not if the disk would get smaller with that. In the second page zeros
only help as long as the seventh one is empty, which shares its cells. After that the second page stays as it is, and the seventh one is lost.

Then it stays as it is, and it can have an old version of some songs in it. As long as the tables count, nobody asks that block. But whenever they are made
anew, and each installation leads to that, the boot program goes by how old the blocks say they are, and can take the wrong one. So the right
songs are copied into a block that says that it is just as old, but has all pages, and comes first: the boot program prefers that one.

If a block takes nothing at all, and says that it has the list, the boot program puts every new list there once the tables were made anew, and finds
none in the next start. It makes the tables anew every time then. Nothing gets lost with that, but a start takes some seconds longer, and the
next installation begins with a repair.

In the second, third and fourth chip the very first block can have the directory or a list, but no part of the map: there the boot program takes
the number 0 for no block at all, and makes all tables anew at every start. It does not mind that itself, and puts such a part there if that is the
first empty block it finds. So the repair moves it to another one. When the first block gets empty, it is put aside like a worn one.

### What the player refuses

`mend_write.bin` looks for itself before it does anything, whatever the computer says. Each order has the number of its page twice, the second time with
every bit turned round.

| Order | It is only done if |
|---|---|
| empty a block | it looks empty, or nothing is in it but tables of this chip, or nothing that can be read while other blocks of the chip can be. Or songs, if each page is in one or two other blocks as well, bit for bit, or has a newer version in both of them. Or if the block that comes right after it in age has all of its own pages in their places, and one for each page of this one |
| write a page | it is the first page of a block that is empty or that nothing can be read in, as above. Right before that the block is emptied. Or it is the next one behind tables, of the same kind. Of a worn block it is what takes it out of the way |
| copy pages of songs | they come into such a block, which is emptied before the first one, or behind the ones that came before. All belong to the same piece of the disk, and each comes to its own place |

The boot program's blocks and those with the system are never touched. What was written is read back and compared, all of it. If a page to be copied cannot be read,
the player says so, and copies it as it is when it is asked once more.

### The maker's driver

It starts from memory with two of its calls left out. With them it writes, before it ends a log, a page to an address that was never set. While all
tables are made anew that page is not needed.

### When it breaks off

Nothing has to be undone. The same command begins again, finds what was only begun, and goes on. In between the player may start: its tables count, or
its boot program makes them anew without a loss, as before.

## On a real player

A repair relies on `mend_write.bin`, and that it does on real chips what it does in the model. `tools/try_mend.py` tries this without a storage that
needs a repair. It works on the running player, and takes two or three minutes:

    tools/try_mend.py [CHIP]          the whole trial, with the first chip if none is said
    tools/try_mend.py --plan [CHIP]   only says which blocks that would be

1. All tables are read twice and kept in a file, as with `--look`. All four chips have to be in order, and nothing may be left to the next start.
2. It picks a block that is full of songs, and an empty one behind it: the one that the player would use last. Nothing but this empty one is ever
   written to or emptied.
3. All 512 pages are copied. The player reads each one back and compares it, all of it. The computer reads them as well, with what they say of
   themselves.
4. Four orders that would lose songs have to be refused: to empty the block with the copy when nobody says where else the songs are, or with a block
   that has others; to write a table over it; and to copy a page to where one is.
5. The block is emptied. All its pages have to be empty, and the first two pages of every other block of the chip as they were.
6. The same with a copy of 64 pages to some of which nothing was ever written, and with three pages of a list. Its sums are wrong, so nobody would
   believe it.
7. The songs are compared with what they were at the beginning, and all that was read before is read once more.

Each step says `RIGHT` or `NOT RIGHT`. The first one that is not right ends it, and the player waits in USB recovery. What was said is kept in the
file with the tables.

Wherever it ends, nothing has to be undone. The player's tables call that block empty all the time, and the next start that puts the storage in order
empties it, like a copy that was only begun. If all tables had to be made anew just then, the boot program would take the block with the songs, not
the copy: that one is as old and has no more pages, and it comes later in the chip. The next trial begins with emptying what is left.

One thing is not tried, as it can never be undone: that a worn block is marked as bad. It is not [done so far](#what-it-does-so-far) either.

## Tests

`tools/test_mend.py`, with the model of the chips that is described [there](store.md#tests). Without anything of the maker's: `mend.bin` reads made-up
pages, also weak ones and some that cannot be read, never tells the chips anything but to read, leaves the pins as they were, and says what is
wrong when the storage does not answer. With the player's own boot program and driver: the whole of
`--look` on a storage in use and on damaged ones, with the cable coming off in between. Nothing may be written, ever. Some 70 pages of each kind are made
hard to read, one at a time, and it has to say whose each one is. And whole installations, each with the
logs in other states: the look before it, the driver that writes, the system in and out again, then two starts of the boot program. Either it ends before
anything is written, or everything is still on the disk. And installations that break off after their first request to write, somewhere, and after the
last one: the reading driver has to wait for ever, and one start of the boot program has to put that right, also if an earlier one was cut off in the
middle. If the player may not start, the driver that writes has to do it. If something would get lost with that, or if the boot program would never get
past the tables, they have to be put in order from the computer first. Everything has to be there afterwards.

`tools/test_remedy.py` is about the repair:

- Without anything of the maker's: `mend_write.bin` gets orders by chance, wrong ones too, for blocks with songs, tables, rubbish and marks in them. It may do what
  the table under [What the player refuses](#what-the-player-refuses) says, and nothing else. A page with songs that is nowhere else has to be there afterwards,
  whatever the order was.
- What is refused so far: for each of these states either everything is in order afterwards, and no block with songs is in no table, or it says why not, and
  no page has changed. What a save leaves that was cut off has to be put in order. That is all that some twenty of these states are about.
- Those that are not refused once more, and the power goes away twice on the way, mostly while a block is emptied: then its pages cannot be read any more, or
  say anything, or still what they said before. Everything has to be on the disk after the repair and after three starts, and when all tables are made
  anew, and no block may count for songs that was just being emptied.
- `mend.py --repair` as a whole, with the emulated player. The cable comes off twice while it writes. What is refused is said in words, no page has changed, and
  a file has all that the tables say. If the first page of a log cannot be read, the look alone says so, too, whatever that page says of itself.
- The trial [on a real player](#on-a-real-player): afterwards the storage is the same, page by page. The power goes away with its first and last steps
  and some in between, and then every song is there after the next start, also if all tables are made anew, and the next trial cleans up. Eleven
  things go wrong that it is there for, from a page that changes after the player has compared it to a program that refuses nothing: it says so in the
  line where that belongs, and stops. And it writes nothing if a chip is not in order.

With `CHIPS=real` in the environment the chips are like those that were measured, in all of these tests and in `tools/test_mend.py`.

With `--all` the last two also have the states that are refused so far: worn blocks that take a table, only a mark or nothing at all, full logs, tables with
nonsense or none, songs that no table names. **Not all of that goes well.** In a chip that is out of good blocks, or without any table, some ways of
being cut off twice end with the maker's program writing to an address that was never set. That is one more reason to refuse them.

Both programs have a folder of their own, and end at once if something is about to be written among [the files of real players](installer.md). What
the boot program finds in memory that it never set is one of three things by chance, as nobody knows what is there in a player.
