# Writing the built-in storage

For developers. What `nand.c` knows about the chip and the boot program, the order it keeps, what the tests do to it, and what can
still go wrong. An overview is in [Storage](storage.md#writing-it-safely).

## The chip

Measured on a player: four chips, each with 2048 blocks of 512 pages of 16 KB. Emptying a block takes 6 to 7 ms, writing a page 5 to 7 ms,
reading one [1.4 ms](storage.md#the-players-own-storage). Copying a full block takes about 4 seconds, and reading the copy back one more:
that is calculated from these times.

- Pages have to be written from the first to the last, without a gap. In blocks written like that every page could be read, with at most 22
  wrong bits in a KB right after writing and 4 once the block was full (40 can be corrected). Behind a gap pages go bad.
- A page of nothing but ones is not an empty page: the controller tells the two apart.
- The chip keeps two bits in a cell, so two pages share their cells. See [below](#what-can-still-go-wrong).

## Its tables

Each chip has its own. A *directory* says where the parts of the *map* are, and the map which block holds which piece of the disk. The *list*
names up to 14 logs, up to 40 empty blocks, and how often each of those was emptied. A log whose pages are not in order also has a
*table*. All of them are written to the next page of their block. While the map or the list changes, a page that is no valid table
stands there: the *mark*. Every page of data says of itself which piece of the disk it is, and every block has a number that is one
higher for a log than for the block it belongs to.

## What the boot program does with them

It looks at the first 64 blocks of a chip, plus one for every 256, for a directory and a list that are valid. If one is missing, which includes
a mark in its place, it makes all tables of the chip anew, from what the first two pages of each block say. A power cut while
something was marked always leads there. What it does then decides how the storage has to be written:

1. A block is bad if one of its first two pages says so. A page that was not finished can say anything, so a good block may look bad.
2. It counts the good blocks, subtracts its own share and rounds down to a multiple of 16. What is left over, 0 to 15 blocks, is the
   *reserve* of the chip. Without one, a single block that looks bad makes the disk 16 blocks smaller. The 128 MB at the end of
   that chip are then emptied, and everything on the chips after it moves. The size can be brought back later, those 128 MB cannot.
3. Of two blocks with the same number, the one that is newer by one becomes the log. If that one has its last page, it is merged at once, before
   the boot program knows where to note that down: the note goes to an address that was never set.
4. Every log's block returns to the list of the empty ones when the log ends, without a look whether there is room among the 40.
5. For a new list it needs an empty block among the first ones. If there is none, it moves the first block there that holds data,
   which can be one of the firmware image. If none holds data either, as in a chip that is still empty, the list goes behind the first ones. The boot program
   does not find it there, and makes all tables anew with every start; and the maker's own program for a computer never gets done with that. It takes no
   more than a cut with the second page of the old list, as its block may look bad then. `find_it_again()` notices a list like that, and when a block
   among the first ones is empty the player starts once more by itself. Then the list is back.
6. Of two lists that are both valid it takes the one it finds first.
7. With fewer than 26 logs and empty blocks in the list it makes the tables anew at every start.
8. For a log in order that has no table it writes one at the start, behind the last page, and a new list. It never looks whether something was
   written. Without the list of the firmware image or the first part of the map of the first chip it waits for ever. And its driver takes anything for
   the table of a log: if the page was not taken, the old contents would pass for the new ones. So `table_page()` looks at the kind of the page and at
   its sum, which every system of the maker writes. If they are not right, [it makes the table again](#a-table-that-is-lost).
9. In that same start it goes on calling the log in order, and its driver takes the table for the next page of the disk. So **in the first start after
   the original system, a computer connected to it, or the installer has written the first pages of a block one after the other**, such as the
   end of a song, the 16 KB behind them are read wrong. In the next start they are right again, as nothing is changed in the flash. The original
   system has this flaw. This one looks for it at every start, also when it only reads: `look_at_logs()`. The test is `behind`.
10. A log that is full up to its last pages is ended in that start, and that goes wrong: see [below](#logs-that-the-boot-program-loses).

The reserve of a chip follows from the number of blocks that were bad from the start. The player that was measured has two in
each chip, and a reserve of 10. If that number is random, one chip in 16 has no reserve, and with four chips 23 % of all players
have such a chip. That is an estimate: no other player has been measured.

## The order

From the first two points and the third follows one rule: **while no valid list is in the flash, no first page is written, no block is
emptied, and no log that has its last page stands beside the block it belongs to.** So:

- A new log gets its first page before anything is marked. If nothing was ever written to the block it belongs to, that one gets a page that says what it
  is, after the log's first page and before the log's table.
- In a merge the copy comes first, all of it, with the number of the old block, so that the log stays the newer one. Then the marks, the map and the list. Then the
  two old blocks are emptied, and only then may the next mark come.
- A log in order becomes the block itself. Before its last two pages it takes the old block's place in the tables, and those two follow
  after that; until they are there, they are read from the old block.
- If a log has to go before anything may be marked, as when the power went away with its first page, the copy is finished, and the old blocks are emptied
  while the tables still name them. If the power goes away meanwhile, the start finds a complete copy among the empty blocks, and takes it.
- One empty block among the first ones is always kept for the lists. Before the block of a list is full, or when it has only its first page,
  the list moves there: three pages of it, while the old one is still valid. Then the old block is emptied. The same goes for each part of the map.
- Logs and empty blocks are never more than 40.

At every start `repair()` looks at each chip: at the empty blocks, whether they are; at every block, whether it is in one table and only in one; and at the last
pages of each log. What was only begun is emptied. What the power went away with is copied to another block, without the pages that cannot be read.

## Logs that the boot program loses

The original system fills the block of a log to its end, and the boot program has to end that log at the next start. It does not manage that, with no power
cut at all and with the original system as well. Seen with the real boot program in the model:

| What the original system leaves | What the next start makes of it |
|---|---|
| all pages in order but the last one, and the log is the last one in the list | It writes the log's table on that last page, empties the old block, and takes the log out of its list. But the map in the flash goes on naming the old block, which is empty now, and **no table names the block of the log** |
| all pages in order, and the last one in the list | a crash, after the old block was emptied. The start after that empties the block of the log, too |
| pages in any order, the last one is one of the disk | It copies them, but not all, or loses the block as above, or crashes |

The 8 MB of such a block read as if nothing had ever been written there. They are still in it as long as the tables are taken as they are. When the boot
program makes them anew, after the next power cut in most cases, it empties the block, as the map names another one.

- **This system finds them** (`is_stray()`): a block in no table is a log of that kind if the map names an empty one for the piece it says it holds.
- A start that only reads treats it as a log, in memory alone (`stray_logs()`), and nothing is written for that. If its pages are in no order and there is no table at
  their end, they cannot be read until a start that writes. `look` says how many such logs there are.
- A start that writes brings it back before it marks anything (`come_back()`): with the first mark the block would be lost if the power went away. The empty block that
  the map names gets all pages in order, so no table has to change for that. Then the block of the log is noted as an empty one, and emptied.
- Meanwhile two blocks hold the same piece, and if the power goes away with one of the lists later, the boot program chooses. It goes by the count in their first pages,
  sixteen values that wrap around. If the copy's is one less than the log's, it takes the right pages however much of the copy is there. But then it merges the two
  at once if the log has a page of the disk as its last one, which leads to the third point above. For such a log the copy's count is four less:
  with that it takes the copy, which is complete by then. Other differences lose pages, or even write past the end of the chip.
- One page is lost for good: the last one of the piece, if only the old block had it.
- If the map names a block with something in it, and the one in no table may still be newer, that one stays as it is: it is not emptied and not used. `look` names it.

Our own logs never get there. One in order becomes the block itself two pages before its end, one that is not in order is merged with at least ten pages
left. The test is `nearly`, and the model looks at the logs in every list that this system writes.

## Everything is read back

The chip says "done" even of a page that nobody can read. So each page is read again at once and compared, all of it, and of a block that was emptied both
ends are looked at. The first time that something is not as it should be, nothing more is written until the next start:

- The save is refused, and what was there before can still be read. For the storage it is as if the power had gone away at this moment.
- The player starts anew by itself as soon as no work is under way and nothing is to be heard, or also while a song plays if even the lists cannot be read
  (`store_tick()`): up to four times in a row.
- Before that, and before it is switched off or another system starts, `nand_aside()` puts the block aside and everything in order, as a start does it after a
  power cut.
- If it was a block with one of the lists, the boot program makes all of them anew in the next start, in the same blocks, and could then wait for ever.
  So this block is put aside right away (`at_once()`), about 30 ms after the chip has refused it. First the directory gets a page that is no directory:
  with that nothing of the lists counts any more.
- A list that was only to move to another block is not lost: until all of it is there, the old one counts.

At every start the lists that the boot program has written are read again as well: the directory, the list and each part of the map have to be there, with the
right kind and sum. An empty page is no good sign either: of a page that the chip has refused, often nothing is left.

If a list cannot be read at the start, the boot program has to make all of them anew, after one more start. It writes each into the block that says it holds that
list, be it right or wrong, and if there is none into the first empty one, which could be the same again. So another empty block among the first ones
gets a **stand-in**: a page that says it is this list, with a wrong sum (`replace()`). The old block is emptied and is one like others from then on, as the
power may have gone away with that page, or the battery was weak. If the chip has refused something there, it is put aside.

A block that was put aside is not marked as bad, because of the reserve: it says of itself that it holds a piece beyond the end of the disk. The boot
program counts such a block as good, and never uses it. With more than nine of them in a chip the storage is only read. If a block has to be marked as
bad, because it cannot be emptied or takes nothing at all, and the disk would become smaller for that, it stays as it is instead, and the storage is only read.

**With a weak battery** a healthy chip refuses things as well, and that says nothing about the block. Below a battery reading of 749 and without a cable
(`battery_weak()`) no block is put aside or marked, the start puts nothing in order, and the storage is only read until the player has been charged. Nothing
that can wait is saved then if ten seconds of tidying up would come with it. Which page was refused is handed on to the next start, as the boot program may have
written a table behind that page, and then the page would count. Once the player is off nobody knows it any more. A page that cannot be read is found all the
same, but one with a wrong bit that the chip does not notice is not.

## Only with the safety net

Some damage that nothing here can prevent makes the boot program wait for ever: see [below](#what-can-still-go-wrong). It does that before
any of this system runs, and no button helps. The safety net is a program of our own that the installer puts into the boot program. It takes control
before the storage is looked at, ends such a start with the watchdog, counts the starts that never got as far as this system, and after three of them goes into USB
recovery by itself.

**That is a way out for the player, but not yet for what is on it.** The programs of the maker that USB recovery loads to write the storage look for the same
tables first, and wait at the same places. So no player gets a system that writes until such tables can be put right from there. What that
takes is [below](#putting-the-tables-right-from-outside).

And without the net nothing is ever written: `nand_try()` looks for it in the boot program that has just started this system, which is still in
memory then. If there is none, or one that is only being tried, the storage is only read, and the notes say so.

## Handing over to another system

The original system, and the part of the installer that runs in the boot program, know nothing of what `nand.c` still has to do.

- **After every orderly way out** they find everything, and every block that the tables call empty is: switching off, USB recovery, the original system, a
  new start because of the storage. `store_rests()` is the last thing each of them does. Out of anything else, such as Back held for 8 seconds or a fault,
  the player restarts 10 ms after the last order to the chip: no order takes that long.
- **After a power cut** they miss the page that was being written, and up to two pages of one block that became complete just then. The next start of this
  system finds them. It has to come first, though: the original driver writes into the blocks that its tables call empty, and does not look whether they are.
- After a second cut, during the start that puts things in order, even a whole block can be missing until then. The boot loader starts the original
  system after three starts that did not last a minute. So the third one only reads (`last_start()`), and a new start because of the storage is not counted.

Putting things in order takes up to ten seconds for each block that has to be copied, most often none or one. If the alarm switches the player on, it rings
that much later.

## A table that is lost

Without the table on its last page nobody knows what a log holds, 8 MB of the disk. That page may not be finished when the power goes away, the chip may refuse
it, and it may have too many wrong bits by now: the last pages that were written in a block have the most. On the one player that was measured, up to 39 in a KB,
where others have 2 or 3, and 40 can be corrected. That page was the table of the log with the root directory.

But all that was in the table is in the pages of the log, too. So `table_again()` puts it together, in memory: from the newest table that can be read, and the pages
of data behind that. Pages at the end that cannot be read do not count. If one cannot be read that is older than the lost table, nobody knows any more what was in it, so
then the 8 MB cannot be read until a start that writes, and with that the rest is there again. What it has found is kept until something is written: the driver has only one
table in memory, and reads it again whenever it has needed another one.

With that, a system that only reads has all of the log, too. One that writes puts the table right in the flash at its next start (`undo()`), or with its next save there.

The same goes for **the last page of data** in a log. If the power went away with it, the boot program believes what it says of itself all the same, and writes a table that
names it. At a start that writes, `undo()` goes back to what was there before. For a system that only reads `without()` does that in memory, as soon as such a page turns
out not to be readable: nobody had been told that it was saved. A page that was saved long ago and has gone bad since then looks the same if it is the last one, and
is treated the same.

## Putting the tables right from outside

What a program has to know that repairs the storage when neither the boot program nor this system starts any more.

**Every page says of itself what it is**, in eight extra bytes, four numbers of 16 bits. The lower half of the first one is 0xff: anything else in one of the first two
pages of a block marks it as bad. Of the upper half, the upper four bits are the kind, and the lowest ones the chip:

| Kind | | Second number | Third number |
|---|---|---|---|
| 4 | data, or the firmware image if the upper half is 0x40 | which piece of the disk | which page of it; in the first page of a block also a count, in the upper four bits |
| 9 | the directory: blocks; in the first chip the first one is that of the image's list, then the parts of the map | sum | upper half: how many |
| 10 | the list of the image's blocks | sum | |
| 11 | a part of the map: the blocks of 256 pieces | sum | lower half: which part |
| 12 | the list of logs and empty blocks | sum | |
| 13 | the table of a log, for the pages before it | sum | |

The sum is that of the first 1,024 bytes, as numbers of 16 bits. The fourth number says how often the block was emptied.

- Of each of the lists only the last page that was written in its block counts. If that is none of its kind, or its sum is wrong, the list is not valid:
  the page before it never counts.
- The pages of data are enough. Of two blocks with the same piece, the log is the one whose first page has a count higher by one, and of its
  pages with the same number the last one counts. What a log does not have is in the other block. In the other pages of a log the count means nothing.
- To make everything anew, the boot program needs one page: anything behind the directory that is no directory. It then goes by the first two pages of each block,
  except for parts of the map that are valid: what they name, it believes. It writes the new lists into the blocks where the old ones are, or into empty
  ones among the first of the chip.
- So **a block that refuses pages has to be out of the way first**: emptied, and with a first page that says that it holds the piece 0x4000 + its own number, count 0.
  The boot program counts such a block as good, and never uses it. This is all that this system does, too (`retire()`). If it was one with a list, another empty block among
  the first ones needs a page that says it is that list, with a wrong sum: there the boot program writes the new one.
- **Never empty a block because it is in no table.** It may be [a log that the boot program has lost](#logs-that-the-boot-program-loses), and nothing else has what is in it.
  A page behind the list that is no list is not enough to bring it back: the parts of the map are still valid, and the boot program empties what they do not name. With
  such a page behind each part of the map as well it goes by the pages of the blocks alone, and finds both.
- If the block does not even take that page, or cannot be emptied, it can only be marked as bad. That is one good block less. In a chip with a
  reserve that costs nothing. Without one the disk gets 16 pieces smaller. What is in the last 16 pieces of that chip has to be saved
  before that, and everything on the chips after it moves by 128 MB: for the file system the disk is lost then, but not the songs in it.

## Tests

`tools/storage_sim.py` runs the player's own boot program and the finished system in an emulator, on a model of the chips. A page that the power went away with keeps
random data, and says of itself what was written, something random, or nothing. The model reports what no chip would allow, such as a gap or a page written
twice, every mark that breaks the rule above, and every list with a log that this system has filled to its end: so a mistake in the order shows without a second
power cut.

`tools/test_store.py`, on shapes of one to four chips and with chips that have no reserve:

| Part | |
|---|---|
| `clean`, `files` | random saves, and a file system that `fsck.fat` finds in order |
| `original` | the original system fills the storage with songs, and is switched off and on. Then every file is the same for a start that only reads, a trial, and one that writes |
| `first` | the very first start of a new player, and one with all tables made anew, cut off at each step in five ways, first of all with the second page of each list. After the next start the boot program has to find its tables, and not make them anew once more |
| `steps` | every kind of saving and tidying up that comes up, cut off at each of its steps in five ways, and now and then in the start after it |
| `cuts`, `recording` | the power goes away anywhere, also while something is recorded. After three cuts in ten a system that only reads comes first, and has to have everything, too. Now and then a look whether the boot program finds its tables at the next start |
| `ends`, `worn`, `dying` | the chip refuses the last pages of a block, some blocks, more and more blocks; the last one also with power cuts |
| `others` | the original system starts in between, reads everything and writes: after each way out, after a cut, and after another one in the start that follows; and a start that only reads |
| `behind` | the ninth point above: the driver alone reads the table as a page of the disk, and this system does not. Nor if the chip has refused the table, and nothing is there or something else |
| `nearly` | the original system leaves logs that are full up to their last pages, and the boot program loses some. What is still in the chips has to be on the disk, for a start that only reads and one that writes, after a cut at any step of it, and if blocks refuse something meanwhile. The same with the pages of such a log in any order |
| `battery` | the battery runs empty while something is saved, and the chip does nothing of what it is told, or only some of it. Switched on before it is charged, the player only reads, and everything is there |
| `notes` | the trials for a real player |
| `lying` | a trial with a chip that says "done" and has not done it, and often with a block that takes nothing any more from then on. The trial ends with that page. If it was one of a list, `nand_tried()` puts the block aside all the same |
| `tables` | the table of a log is missing, or cannot be read, or holds something else: while the system runs, at the next start, and at one that only reads. Each time all of the log can be read |
| `unseen` | the chip refuses a page that the boot program writes, a list, a part of the map or the table of a log, and often nothing is left of it, and nothing more goes into that block. The boot program never looks. If it does not wait for ever, this system has to find it. One that only reads says nothing wrong, and does without the table |
| `at_once` | the block of a list takes nothing any more, and the power goes away right after the save that found it out, or while the block is put aside. The boot program never waits for ever then |
| `without_net` | nothing is written without the safety net |

After every start all blocks are accounted for, the disk must have kept its size, and what was saved is compared.

## What can still go wrong

- **Two cuts.** The power goes away with one of the first two pages of a new block, a few milliseconds for every 8 MB, and then again while the
  boot program writes its own list in the next start, about 20 ms for each file that was open. A chip with a reserve loses nothing. In one
  without, the disk gets smaller, with the loss described above. An empty battery does not lead there: without a cable the boot program
  switches off below a battery reading of 683, before it looks at the storage.
- **A list's block dies while the boot program writes into it.** It never looks whether a page was taken. If that was the list of the firmware image, the
  first part of the map, or the directory that names them, all in the first chip, it waits for ever, with the original system as well. It writes there only when it
  makes the lists anew, after a power cut, so this is rare: but nothing here can prevent it. With the [safety net](#only-with-the-safety-net) the
  player then goes into USB recovery by itself. Without it nothing would start any more. The same can happen if the power goes away in the 30 ms in which
  this system puts such a block aside.
- **Once in the life of a chip**, one cut can be enough: with the second page of its directory, and of the first list and the first part of the map that the system
  changes in it. On a new player those come in the first start. Nothing protects them, as there is no empty block among the first ones yet. The block may
  look like a bad one then, and only a chip without a reserve loses anything by that. The next start that writes empties the block.
- **A block that cannot be emptied any more**, or does not even take its first page, in a chip without a reserve, or one that has used it up: from then on
  the storage is only read. If it was a block with one of the lists and cannot be emptied, it has to be marked as bad all the same, and the disk gets smaller.
- **A log that the original system has filled**, or the boot program with a table on its last page, stands beside its old block until the next start of
  this system has copied it. A cut within the 40 ms in which that is noted down leads to the third point above: one page of the storage may be damaged. And
  what [the boot program has lost](#logs-that-the-boot-program-loses) and then emptied, before this system was there, nobody can bring back.
- **Pages that share their cells.** A cut while a page is written may damage one that was written earlier, about six pages before. The model does not do that yet.
- **While a computer copies songs**, up to 64 KB that it takes for saved are still in the player's memory, for a moment. A fault or an empty battery
  loses them. Pulling out the cable does not.
- The boot program itself neither looks whether its pages were taken nor keeps the order above.
