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
- The chip keeps two bits in a cell, so [two pages share their cells](#pages-that-share-their-cells).
- The last page of a block that is not full yet [can be weak](#the-last-page-of-a-block). On a player that had been used for a long time the tables of two logs had 32 to 39 wrong bits in a KB, the blocks of songs at most 7.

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
   the boot program knows where to note that down: the note goes to an address that was never set. If only that page is missing, the start after that does it.
4. Every log's block returns to the list of the empty ones when the log ends, without a look whether there is room among the 40.
5. For a new list it needs an empty block among the first ones. If there is none, it moves the first block there that holds data,
   which can be one of the firmware image. If none holds data either, as in a chip that is still empty, the list goes behind the first ones. The boot program
   does not find it there, and makes all tables anew with every start; and the maker's own program for a computer never gets done with that. It takes no
   more than a cut with the second page of the old list, as its block may look bad then. At the next start a list like that
   moves to an empty block among the first ones (`renew()`), for which one is made if there is none (`find_spare()`).
   A directory that names block 0 for a part of the map counts as damaged, and the chip's tables are made anew with every start. So only the directory and the list ever go to block 0.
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
10. In that start it looks at one log of each chip, the last one in the list, and only if that needs a table. If the block of this log has all of its pages, or all but one, the log
    is ended before that, and that goes wrong: see [below](#logs-that-the-boot-program-loses). With valid tables a start writes nothing else.
11. The directory and the list of logs are written in pairs. A page with an odd number only says that the next one is coming, and if it is the last one, all tables are made
    anew. So each list ends with an even number.
12. If it ends a log before it knows where to note that, and the memory that it never sets happens to hold zeros, the note goes to the first block of the chip. That is a part of the map behind
    the directory, and in the next start it passes for the directory: the parts of the map are looked for in blocks of the disk. If the power has gone away while the
    list was being written, the new tables are even written there. This system [changes nothing](#only-what-is-in-order-is-written-to) then.
13. It takes a block for an empty one if its first two pages say so. What the power going away has left of a page can say that, too, and then a list is written over it. If that
    cannot be read, this system has the tables made anew at its start.
14. If the power goes away while it makes the tables anew and has a full log to end, the parts of the map may lie in the middle of a block, where the next start does not look for them, and a block that held
    nothing but the word which piece it is may be empty again. The next start then takes the log of that piece for the block itself: the page that was saved first reads as page 0, whatever it was. The
    pages still say which ones they are, but no driver looks at that while it reads. One cut and two starts are enough, with the original system alone.

The reserve of a chip follows from the number of blocks that were bad from the start. The player that was measured has two in
each chip, and a reserve of 10. If that number is random, one chip in 16 has no reserve, and with four chips 23 % of all players
have such a chip. That is an estimate: no other player has been measured.

## The order

From the first two points and the third follows one rule: **while no valid list is in the flash, no first page is written, no block is
emptied, and no log that has its last page stands beside the block it belongs to.** So:

- A new log gets its first page before anything is marked. If nothing was ever written to the block it belongs to, that one gets two pages that say which piece it is (`put_marks()`): else the boot program would
  take the log for the block itself, and everything in it would be in another place. If one of the two cannot be read well, both are written anew into an emptied block (`poor_marks()`), by whoever opens a log there,
  and at each start for every log in the list, before any list is marked.
- In a merge the copy comes first, all of it, with the number of the old block, so that the log stays the newer one. Then the marks, the map and the list. Then the
  two old blocks are emptied, and only then may the next mark come.
- A log in order becomes the block itself. Eight pages before its end it takes the old block's place in the tables, and the rest follows
  after that; until it is there, it is read from the old block.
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

- **This system finds them** (`is_stray()`): a block in no table is a log of that kind if the map names an empty one for the piece it says it holds. It then treats it as a log, in memory
  alone (`stray_logs()`), up to four of them in each chip, and everything in them can be read. If the pages are in no order and there is no table at their end, they cannot. `look` says how many such logs
  there are.
- **It changes nothing in such a storage**: see [below](#only-what-is-in-order-is-written-to).
- **Two lost logs of the same piece**: an older page of the list still names the one that the original system had last, and that one counts (`lost_one()`). If the list has been in another
  block since, nothing says which one is newer, and the first one that is found counts.
- **What the map names counts.** If that block has something in it, the original system has filled the piece again and merged it since, and everybody has read that one. If it has written there
  again, and nothing is merged yet, the new log is in the list, and that alone is read. What only the lost log has takes a computer.
- Such a log is always in order. In 7,400 stories with the maker's own programs, half of them with a cut somewhere, 288 logs were lost like that, and none had its pages in another order.

A log that is not the last one in the list, or that leaves two pages or more of its block empty, is not lost. It stays a log, and the first start of this system that writes merges it if fewer than eight are
empty. A full one comes first, before it can become the last one of the list, and its chip before all others: after a start that has made the tables anew it may be the last one already, and then the next start
of the boot program loses it, unless this system has ended it before. As long as it is there, the boot program copies it in every start, into the block that it would use next, and never looks what is in there. So the
merge goes into the block that would come last (`take_the_last()`): if the power goes away meanwhile, nobody writes over what is there of it.

Our own logs never get there. One in order becomes the block itself eight pages before its end, one that is not in order is merged with at least ten pages
left. It takes that many because of power cuts in a row: if the power goes away while a start writes the table behind a log, that page cannot be read, and the next
start writes one more. This system has no say in between. Up to seven starts can be cut off there before a log would have to be ended.

There is one more moment: about 20 ms, from the last page of such a block until the old one is empty. No list may be written then by anybody, as the third point above says. This
system does not do it. But if the power went away right there, the boot program might, to note down the table of another log, and the power could go away with
that as well. So before a log becomes the block, the one that a start would look at gets its table from this system (`quiet_start()`). Then a start has nothing to write.

### A log of our own that looks like a bad block

The power can go away with the second page of a log, or with the table that the boot program writes there. What that page says of itself is chance then, and mostly that the block is a bad one. As long
as the tables count, that is no matter. But if the power goes away once more while the boot program writes a list, between the two pages that belong together, the next start makes the tables anew,
takes the block for a bad one, and leaves the log out. It empties nothing, as it does not touch a bad block. But for this system it was a block in no table.

- **The count tells** (`is_stray()`): a log is newer by one than the block of its piece, and on a chip where only this system has written nothing else in no table is.
- **It comes back first** (`stray_logs()`), before anything is emptied or marked, in memory, and for a system that only reads that is all. The next list names it, and the log is copied at once (`undo()`), as with
  any page that the power went away with. If the power goes away meanwhile, the next start finds it once more. What was found counts only for the page of the list that it was found for, and after a
  try that failed it is looked for again: whether the pages of a log are in order is in memory as well.
- There is room for four of them in each chip. More would take ten cuts in a row, each at the right moment. Then nothing is emptied, and nothing is written.

The part `second` of `tools/test_store.py` makes such logs in both ways, and cuts off the start that brings them back, or lets the chip refuse a page of it, also with a weak battery.

### What the original system does after that

The map still names the old block, which is also in the list of the empty ones. So sooner or later the original system uses it for something else, and from then on its tables are wrong:

- **One block for two pieces**, or as the map's block and the log of the same piece, or for a list. The first piece reads what the other one has, and its next merge empties
  that one's block: songs are lost that had nothing to do with the first loss.
- **A page in any block.** It begins a new log with every page, each in a block that it calls empty and that is not. The page goes over the first one that is there, and says
  of itself which piece it is of. So the first page of a block says one piece, and all the others are of another one. With new tables the boot program goes by the first pages.
- **A log in a block that was emptied meanwhile**: the first pages are empty, and the songs come after them. With new tables it is an empty block.
- **Lists that begin in the middle of a block**, with nothing in the first page: whoever takes that for an empty block cannot write there.

### What cannot be read

A page that cannot be read, a table that cannot be read, or one that names a block that does not exist: while something is only read, each of these is an error of that one request. All the rest
goes on, reading and writing, and no new start is asked for, since none would change anything: the next one looks at all tables anyway. Only if something was to be written and could not be,
the storage closes. `errors` in `tools/test_store.py` has each of them, before a start and after it, for a system that only reads and for one that writes, and counts the starts asked for.

When a block is copied, a page of it that cannot be read is copied, too. The copy gets a right sum, whatever is in it, and nobody would ever know again: a song would have a click, and a part of the
file system's table would lead to wrong places, over which something is saved later. The driver of the original system never says that it could not read something, neither before nor after that. So
in each sector that is lost the first 16 bytes become a mark (`mark()`), and a sector with that mark is an error, wherever it is by now (`marked()`), until it is saved anew. All other bytes stay as
the chip gave them. In the file system's table the mark is four clusters that nobody can use. The chip says of each KB whether it could be corrected, so of the rest of such a page nothing is lost.

### Pages that share their cells

If the power goes away while a page is written, a page up to six before it can be damaged as well, however long ago that one was saved. Nothing can bring it back, but it must never take more along than itself:

- **The first two pages tell a good block from a bad one.** When one of the lists moves to another block, the old block stays until there are so many pages in the new one that no cut can reach the
  first two any more: that are seven, as no list ends on a page that may be weak (`renew()`). A log whose first two pages have become weak or cannot be read is copied to another block at the next start
  (`looks_bad()`), before the boot program could take it for a bad one.
- **The table of a log and the list** are pages like any other: the page of data is written first, then the table, then the list. If the table goes along with the list, all pages before it say
  themselves what they are, and the table is made again from that.
- **A page of data in a log** then counts as it was before it was saved for the last time. For the file system's tables and folders a state that is a moment old is worth more than an error, as of a page that
  cannot be read no part could be saved again. But it is noted: `look` says how many of these there were and names the first sector of the last one (`gone_with()`).
- **At the end of a copy** the last six pages are looked at again (`take_back()`), and from the end on: a damaged page in the middle does not mean that the ones behind it are missing (`lacks()`).

In the model a damaged page holds chance from then on and cannot be read, and what it says of itself may be right or chance, too. The part `cells` makes such cuts wherever that matters.

### Weak pages

A page can be read with up to 40 wrong bits in a KB. The driver reads with the highest clock that its table allows, and what has 24 or more (`MANY`) once more with the slow one. Only if that does much better,
at least eight bits, it is the clock, and after eight such pages in a row, each counted once, the player goes on without the high one.

When the player is switched off (`nand_aside()`), the first page of the disk that was read with 32 or more (`HARD`) since the start, or only with other levels, is saved once more, if it still is like that.
Only one after each start: a chip in which all pages are like that would only wear faster. A page of the firmware image does not count, as nothing is ever written there. The table of a log may have as many: if it cannot be read any more, it is put together from what the pages say (`table_again()`). A list that
cannot be read is asked for three times before all lists of its chip are made anew.

**A page of a list, or the table of a log, is looked at right after it was written.** In a healthy chip it has 2 to 4 wrong bits, and never more than 13. One with more than 16 (`HEALTHY`) is written once more, and
if the next ones in its block are no better, the list goes to another block. That only chooses between places. The blocks at the front of a chip, where the lists are, wear out first, and may give 18 to 28 in
each page, and go on working for long. So what counts is what is usual in this chip: seven more than the best of its lists has at the start (`missing()`). If no block at the front keeps to that, the limit rises to
23, and then to 31, and the same blocks are tried once more (`put_list()`). Only 32 or more count as refused. A block that was given up for nothing else is one like others at the next start.

### The last page of a block

The page that was written last in a block can have 24 to 40 wrong bits in a KB right away, or more, if its number can be divided by four. That was measured on a healthy player, with the pages 108, 124, 172,
184, 188 and 412 of six blocks; no other last page was like that. As soon as there is another one behind it, it is as good as all others. So it says nothing about its block, and nothing may be left like that:

- **The list, the directory or a part of the map never ends there.** `program()` writes the mark and the list once more, and it ends two pages further on. Only then is anything emptied or begun. So every other
  change of a list takes four pages instead of two. What another system has left like that gets such a pair at the start (`lists_rest()`).
- **A page of the disk that cannot be read right after it was written** is not refused, but in doubt: when the next page of its block is there, most often the table of its log, it has to be right (`doubt`).
  The table of a log is written up to four times, one behind the other.
- **A log whose last page may be a weak one** gets its table behind that in a quiet moment, before the player is switched off, and at the start (`rest()`). Else a page whose save was confirmed could pass for
  one that the power went away with.

A chip with 16 pages in a block keeps one bit in a cell and is not like that. In the model such a last page has 30 wrong bits, give or take 6, any other last one 14, each a little different with every reading, and
4 as soon as there is another one behind it (`Flash.bits()`).

### Is it the page that was asked for?

A sum tells whether a page is right, but not whether it is the right page. Each says of itself which one it is, and before a page goes into a copy that is compared (`the_one()`). If it is another one,
or if nothing has arrived in memory, it is read again, after the page beside it, until two answers in a row are the same. Then that is what the flash holds, and what everybody reads there, so it is
copied like that: the original system leaves such pages, a table or pages of any other place in a log that it goes on calling in order. Only if each answer is another one, the copy ends there, the
old block stays, and nothing more is written. Two kinds of pages do not say which one they are, and are right all the same: an empty one that the original system has copied, with 0xffff, and a table in the
block itself. In a trial each page is read twice, and before a block is emptied all pages of its copy are read once more and compared with what was written (`still_there()`). `sums` reads what all
pages in use say of themselves, and says how many of them are read as another one: none, in a storage that only this system has written.

### Only what is in order is written to

All of that could be put right on the player, but each step of it would need the same care as a save, against every state that the original system can leave. A mistake there costs songs, and a computer
can copy everything first. So this system only writes to a storage that is in order. If one chip is not, it gives not one order to write or to empty anything, to none of them, and
goes on reading as well as it can. `nand_closed()` says why, and so does `look`:

| | |
|---|---|
| -1 | too many blocks of a chip are worn, or one of them still holds old songs and cannot be emptied, or a start could not put everything in order |
| -2 | a table cannot be read, and this system has not written the last one; or one names a block that does not exist; or more than sixteen blocks of a chip do not say what is in them |
| -3 | a block is in two tables: whoever saves to the one piece destroys the other |
| -4 | a block with a piece of the disk is in no table: the boot program has lost a log |
| -5 | a block holds another piece of the disk than the table says, or its pages in other places, or a log has been emptied by mistake |
| -6 | the same place has failed once more for the same reason after a new start, so that did not help |

Another start does not change that. The way out is a computer that copies everything, makes the storage new, and copies it back.

### What the listener reads

What was kept before is there all the same. What is new can't be, if the storage has closed for now, or for good and no card is in ([where things are kept](storage.md#what-the-player-remembers)), and
every program has to say why. It asks `or_closed()` in `library.c` before
it says that a card or a computer is missing (`no_place()` and `no_save()` do that, too): if this version writes to the storage, and it has closed, it is **Built-in: see Settings** instead, since nobody has to buy a
card for that. Only there, below the row of the storage in Settings, is room to say what helps (`say_closed()` in `shell/help.c`):

| `nand_closed()` | |
|---|---|
| 1 | Nothing can be saved until you switch off and on; or, while the battery is weak, until the player is charged |
| -1 | Worn out: everything still plays, but nothing more can be saved |
| -2 to -6 | Everything still plays, but nothing is saved until a computer repairs it |

The size of the storage, and in Files how much of it is free, stay on show: they can still be read. A version that only reads this storage (`nand_writes` 0) says none of this, as there a card or a computer is
what is missing. `sim/closed_test.py` leads through every state, without a card, with one, and with one that is locked, to every place that says something.

`in_doubt()` looks at all chips before the first of them is changed. For the last two reasons it has to read what the first pages of all blocks say, and of a block that is full the last one, too: up to a second for each chip. That is only
done if another system has written the list last. What this system has written it can always put in order, wherever the power went away and whatever the chip has refused, and how
often: a storage that it was allowed to write to stays one.

How does it know its own work? **Each list that it writes is signed** (`sign()`): a list has room for sixteen logs, and only fourteen are ever used. In the place of the fifteenth is
[a number that is made of all others in it](#the-signature-of-a-list): which block is the log of which piece, which ones are empty, and how often each was emptied. Neither the boot program nor the original system
looks at that place, and both hand it on as it is: seen in 336 starts and 336 saves. When the boot program notes that a log has got its table, the number stays right. With every other change, by the original
system or as a log is lost, it is wrong. When the boot program has made the tables anew the list says nothing about who was there before it. Then the older pages in the same block do (`was_ours()`): those that
cannot be read, and those in which no block was ever emptied, are passed over, and the first other one counts. If the list has just moved, and the only page in its new block cannot be read, the old
block still has the one before. If the block of the list has died, nothing of that is left: then a page that `replace()` has put
into the other lists, if it is one of their last 16.

The tests are `nearly`, `before_us`, `taken` and `in_a_row`. With every start of any test the model looks at the tables by itself, from outside, and says whether they are in order. If this system then
writes to a storage that is not, or does not write to one that is, the test fails. It looks at the logs in every list that this system writes, and at every page that the boot program writes: none may go to a wrong place,
whatever is in the memory that it never sets, chance or zeros.

## Everything is read back

The chip says "done" even of a page that nobody can read. So each page is read again at once and compared, all of it, and of a block that was emptied both
ends are looked at. Refused is what reads as something else, or cannot be read at all, [the last page of a block](#the-last-page-of-a-block) aside. How many of its bits are wrong does not matter. The first time that something is not as it should be, nothing more is written until the next start:

- The save is refused, and what was there before can still be read. For the storage it is as if the power had gone away at this moment.
- If it was one of the lists, a part of the disk may not be found any more until the next start. Reading that is an error, and never something old or empty (`says_so()`).
- The player starts anew by itself (`store_tick()`), but only when nobody looks: in the dark, with nothing open but the page of the battery, nothing playing or pausing, no recording and no
  timer, no computer at the cable, and no book whose place is only in memory (`books_kept`: it has said that this is kept until the player is switched off). That start is as dark and quiet
  (`IN_THE_DARK`). Only when a computer is to copy something it comes at once, before that gets the drives (`store_first()`). No more than four times in a row, and never twice for the same:
  the place that failed and the reason go from start to start (`stop()`, `fault` in `crash.h`), and if both come again it is closed with -6.
- Before that, and before it is switched off or another system starts, `nand_aside()` puts the block aside and everything in order, as a start does it after a
  power cut.
- A block with one of the lists that refuses something closes nothing and needs no new start (`put_list()`): the list is in memory, so all of it goes into the empty block that is furthest in front, and if that one
  refuses as well into the next, a few times. A page that is not there right gets others behind it first, but not if it still looks empty: the boot program would take such a hole for the end of the block.
  Only when the new list is there the old block is emptied. If that fails, zeros go over its last page, with a sum that is not 0: a page of zeros with the sum 0 would be a list that counts. The next start puts it aside.
  If nothing else is empty among the first blocks, an old one that was only full takes the list once more; then no list counts for some milliseconds, and a cut there only makes the boot program make them anew.
- A block that keeps its old list whatever is done could be found before the new one. Then the storage is only read from the next start on.

At every start the lists that the boot program has written are read again as well: the directory, the list and each part of the map have to be there, with the
right kind and sum. An empty page is no good sign either: of a page that the chip has refused, often nothing is left.

If a list cannot be read at the start, the boot program has to make all of them anew, after one more start. It writes each into the block that says it holds that
list, be it right or wrong, and if there is none into the first empty one, which could be the same again. So another empty block among the first ones
gets a **stand-in**: three pages that say they are this list, with a wrong sum (`replace()`). One would do, but the boot program goes on behind it without a look, and could wait for ever if the block
takes no more than that. If it does not take all three it is put aside as well, and the next empty one is tried. The same if another list refuses its page meanwhile: that one gets a new block, too. The old block is emptied and is one like others from then on, as the
power may have gone away with that page, or the battery was weak. If the chip has refused something there, it is put aside.

A block that was put aside is not marked as bad, because of the reserve: it says of itself that it holds a piece beyond the end of the disk. The boot
program counts such a block as good, and never uses it. With more than nine of them in a chip the storage is only read.

**What was in such a block must never count again** (`harmless()`). The boot program makes its tables anew with the next cut that hits a list, or when another system is installed. It then
takes what the first two pages of each block say of themselves, also if they cannot be read. If the old block is one step older than the new one, that passes for its log, and all is well. From the
next copy of that piece on it takes the old one: 8 MB of songs would be gone.
So the block is emptied before it gets its page. If the chip refuses that, the block is marked as bad, but only if the chip has one to spare, as the disk would become smaller otherwise.
If it has none, the first page is written once more, over what is there. Nobody can read it then, but the driver hands on what it says of itself. A write only adds charge, and the chip mixes the
contents of a page in the same way each time: a bit that was the same before stays, any other one may come out either way. So all of it is written as it was, but for a few high bits that are 0 in
the number of every piece. The block then is what it was, or no piece at all, but never another one. What it says is read again each time, up to twelve times. A list is not written over, as it
could become another list. Only if none of these bits changes does the block stay as it is, and the storage is only read from then on. One that gets empty but keeps no page is left empty, as half a page could look like a
bad block.

**With a weak battery** a healthy chip refuses things as well, and that says nothing about the block. Below a battery reading of 749 and without a cable
(`battery_weak()`) no block is put aside or marked, the start puts nothing in order, and the storage is only read until the player has been charged. Nothing
that can wait is saved then if ten seconds of tidying up would come with it. Which page was refused is handed on to the next start, as the boot program may have
written a table behind that page, and then the page would count. Once the player is off nobody knows it any more. A page that cannot be read is found all the
same, but one with a wrong bit that the chip does not notice is not.

A start that only reads puts nothing in order, but what it reads has to be right. It takes the last pages of a new block from the old one if they are not there yet (`open_end()`), and what
was there before in place of a page that was refused or not finished (`without()`). The boot program goes by the sum of a list, and does not ask whether the chip could read it. So
does this system as long as it only reads (`sum_is_right()`): else nothing on that chip could be read before the player is charged.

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

There is one exception, for trials. A net that is only being tried looks after a start if a computer has left a number in memory before, and after those
that follow if this one comes to nothing. `tools/player.py try` leaves one before each of its starts. So for `write` and `files` such a net is enough, if what it has left
behind says that it has looked after this very start.

## Handing over to another system

The original system, and the part of the installer that runs in the boot program, know nothing of what `nand.c` still has to do.

- **After every orderly way out** they find everything, and every block that the tables call empty is: switching off, USB recovery, the original system, a
  new start because of the storage. `store_rests()` is the last thing each of them does. It also gives the last log of each chip its table (`nand_leave()`): else the boot program
  would write one, and the original system would take that for the next 16 KB of the disk in its first start, the ninth point above. What it writes there meanwhile would stay
  wrong. So the next start has nothing to write, and the power may go away with it. Out of anything else, such as Back held for 8 seconds or a fault,
  the player restarts 10 ms after the last order to the chip: no order takes that long.
- **After a power cut** they miss the page that was being written, and up to eight pages of one block that became complete just then. The next start of this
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
- So **a block that refuses pages has to be out of the way first**: emptied, and with a first page that says that it holds the piece 0x7000 + its own number, count 0.
  The boot program counts such a block as good, and never uses it. This is all that this system does, too (`harmless()`). The number has to be below 0x7f00, as the boot program has no
  memory for more, and three bits of it tell it from any piece of the disk, in case it has to go over an old page. If it was one with a list, another empty block among
  the first ones needs a page that says it is that list, with a wrong sum: there the boot program writes the new one. If a part of the map refuses its page meanwhile, its block has to be out of the
  way before that: it still names blocks to which nothing was ever written, and the new list goes into one of those.
- If the boot program finds no empty block for a list among the first ones, it copies one with data away from there, and also one that was put aside. The copy then names another block than the one it is in.
  Nothing is wrong with that one: it is emptied, and is one of the empty ones again.
- **Never empty a block because it is in no table.** It may be [a log that the boot program has lost](#logs-that-the-boot-program-loses), and nothing else has what is in it.
  A page behind the list that is no list is not enough to bring it back: the parts of the map are still valid, and the boot program empties what they do not name. With
  such a page behind each part of the map as well it goes by the pages of the blocks alone, and finds both.
- If the block does not even take that page, or cannot be emptied, it can only be marked as bad. That is one good block less. In a chip with a
  reserve that costs nothing. Without one the disk gets 16 pieces smaller. What is in the last 16 pieces of that chip has to be saved
  before that, and everything on the chips after it moves by 128 MB: for the file system the disk is lost then, but not the songs in it.

### The signature of a list

A list of logs is a page of the kind 12. It begins with 144 numbers of 16 bits, each with its lower byte first:

| Numbers | |
|---|---|
| 0 to 55 | 14 logs with four each: the piece of the disk (0xffff: there is none), its block, its last page, its age |
| 56 to 63 | room for two more logs, that the driver never uses: 0xffff, but for the signature in **57 and 58** |
| 64 to 103 | 40 empty blocks. 0xffff: none, 0xfffe: something that only stands for one |
| 104 to 143 | how often each of these was emptied |

The signature has 32 bits, the lower half is number 57, the upper half number 58. It is made of the numbers 0 to 143 in this order, without 56 to 63, and without the last page and the age of each log (2, 3, 6, 7 and so on
to 54, 55). It begins with 0, and for each of them `n = (n ^ number) * 0x01000193 + 1`, of which the lower 32 bits are kept. The sum in the extra bytes comes after that, and goes over the signature, too.
`signature()` in `tools/storage_notes.py` does the same. A list with 0xffff in all 144 places would have 0x23c14fb8; one with the log 2, 42, 500, 0 in the first place and the block 18, emptied 7 times,
in the first place of its kind 0x7fad4779.

- **Right**: this system has written the list. With the lowest bit turned round (57 ^ 1) it has, too, but it was a start that had not looked at the empty blocks yet: the original system can leave some
  that are not empty.
- **Anything else**: another one has, and the next start of this system looks at everything before it writes.
- The marks, whose sum is wrong on purpose, are signed as well.
- If the block of the list has died, nothing in it can be asked any more. The block where the list was before knows as well, if it is still there. If not, the other lists say it, one of their last 16 pages:
  one that is signed, or in the directory a page of the kind 4, with 0x48ff + 256 times the chip as its first number, and 0x7000 + the number of the dead block as the second. Behind it are the
  pages that the boot program has made anew since, two or three for each time the power went away before this system had its turn. What is further back does not count: somebody else may have written since.

A program that puts a storage in order from outside should not sign, but leave 0xffff there: then the next start checks its work, writes only if everything is in order, and signs its own lists.
What it checks in each chip: the directory, the list of logs, all parts of the map and in the first chip the list of the image's blocks can be read. No block is in two tables. No block outside of them holds data, but
for those marked as bad or put aside. The first two pages of each block in the map and of each log, if there is something in them, say its piece of the disk, and the first page of a log is not empty.

## Tests

`tools/storage_sim.py` runs the player's own boot program and the finished system in an emulator, on a model of the chips. A page that the power went away with keeps
random data, and says of itself what was written, something random, or nothing. The model reports what no chip would allow, such as a gap or a page written
twice, every mark that breaks the rule above, and every list with a log that this system has filled to its end: so a mistake in the order shows without a second
power cut.

**With `CHIPS=real` before any of these commands the chips do what was measured on those of a player** (`tools/chips_sim.py`; `tools/test_chips.py` compares it with the numbers).
The power then goes away after so many microseconds. A page that was broken off early looks empty, and what is written over it later is lost, or its partner is: two pages share
their cells, and the second one takes the first one along, however long that has been there. A block whose emptying was broken off looks empty, and is not. And the last page of a
block may be weak: `CHIPS=real:38` gives it 38 wrong bits after a start, of 40 that can be corrected, `real:level` another reading level, and with `real:lost` nothing can read it.
`CHIPS=real+rules` also reports whatever the system does that such chips do not forgive. `Flash.way` may be a number of microseconds, or `('row', n)` for one row of what was
measured. Without `CHIPS` all is as described above.

`tools/test_store.py`, on shapes of one to four chips and with chips that have no reserve:

| Part | |
|---|---|
| `clean`, `files` | random saves, and a file system that `fsck.fat` finds in order |
| `original` | the original system fills the storage with songs, and is switched off and on. Then every file is the same for a start that only reads, a trial, and one that writes. Then all trials that `tools/player.py try` knows, also the longer one, and with a file damaged in between, which it has to find |
| `first` | the very first start of a new player, and one with all tables made anew, cut off at each step in five ways, first of all with the second page of each list. After the next start the boot program has to find its tables, and not make them anew once more |
| `steps` | every kind of saving and tidying up that comes up, cut off at each of its steps in five ways, and now and then in the start after it |
| `cuts`, `recording` | the power goes away anywhere, also while something is recorded. After three cuts in ten a system that only reads comes first, and has to have everything, too. Now and then a look whether the boot program finds its tables at the next start |
| `ends`, `worn`, `dying` | the chip refuses the last pages of a block, some blocks, more and more blocks; the last one also with power cuts |
| `others` | the original system starts in between, reads everything and writes: after each way out, after a cut, and after another one in the start that follows; and a start that only reads |
| `behind` | the ninth point above: the driver alone reads the table as a page of the disk, and this system does not. Nor if the chip has refused the table, and nothing is there or something else |
| `nearly` | the original system leaves logs that are full up to their last pages, and the boot program loses some, also with zeros in the memory that it never sets. Then nothing is changed whatever is asked for, and what is still in the chips can be read. The same with the pages of such a log in any order, and if the original system has written to that piece again. If none is lost, everything goes on, after a cut at any step of the first start, too, and if blocks refuse something meanwhile |
| `before_us` | the original system alone, and the power goes away up to three times in a row, while it saves or while the boot program starts. What this system then writes to is in order, and nothing in it is missing |
| `errors` | a page or a table that cannot be read, or that names a block that does not exist: see [above](#what-cannot-be-read) |
| `taken` | the original system is used alone for some days, loses logs or not, and may go on with wrong tables. Then this system starts, now and then with an old note of its own in the directory. If something is not in order it leaves everything as it is. Else the power may go away anywhere in that start, what could be read has to be the same, and nothing that is saved from then on may be lost, not with new tables either. The original system then reads the same |
| `unread` | the last page of a list cannot be read any more, while songs are copied, when the player is switched off, or when the power goes away: what is in memory then must not become a list |
| `aside` | blocks with songs refuse to be emptied, or refuse pages, and are put aside. Three times the boot program then makes the tables anew, and in between either system writes to the same pieces again: nothing old may come back, and the disk keeps its size |
| `battery` | the battery runs empty while something is saved, and the chip does nothing of what it is told, or only some of it. Switched on before it is charged, the player only reads, and everything is there |
| `notes` | the trials for a real player |
| `lying` | a trial with a chip that says "done" and has not done it, and often with a block that takes nothing any more from then on. The trial ends with that page. If it was one of a list, `nand_tried()` puts the block aside all the same |
| `tables` | the table of a log is missing, or cannot be read, or holds something else: while the system runs, at the next start, and at one that only reads. Each time all of the log can be read |
| `unseen` | the chip refuses a page that the boot program writes, a list, a part of the map or the table of a log, and often nothing is left of it, and nothing more goes into that block. The boot program never looks. If it does not wait for ever, this system has to find it. One that only reads says nothing wrong, and does without the table, also when another chip cannot be read at all |
| `at_once` | the block of a list does not take a page, in the middle or right at the beginning of a new block, and now and then it does not get empty, or the next one is no better. Each save goes through without a new start. Then the power may go away: nothing is lost, and everything can be written again |
| `marks` | the power goes away with one of the two marks of a piece that is only in its log, or one of them cannot be read later: from the next save there on, or the next start, both are right again. All tables are then made anew by what the blocks say, and everything still has to be in its place |
| `cells` | the power goes away and takes along another page of the same cells, wherever that matters, and once more in the start after it |
| `everyday` | the original system saves small things everywhere, until there is no empty block among the first ones. Then this one goes on |
| `tired` | [weak pages](#weak-pages): what counts for the clock, what is saved once more and when, logs whose table can hardly be read, and the table behind a last page that may be weak |
| `worn_front` | each page in the blocks at the front, where the lists are, has 20, 24 or 28 wrong bits as soon as it is there: everything is saved and read right, also after several starts, and a start that has nothing to do does not empty one of them after the other |
| `asked_again` | a page of a list can be read only at the second or third asking: then nothing is written. If never, all lists of its chip are made anew. And a page is weak right after it was written: it counts as long as it can be read |
| `asked_for`, `changed_later` | the chip gives another page than the one asked for, or nothing at all, or a page of a copy changes while the rest is written: no copy may take the place of what it was made from then |
| `odd_pages` | the boot program and the original system have left a block with a table somewhere in it, and with empty pages that do not say which ones they are: a copy of it comes to its end, and holds the same |
| `next_one` | a recording begins a few pages behind the last one, near the end of a block: no piece of it may take more than 14 pages of the flash, 11 with one bit in a cell |
| `without_net` | nothing is written without the safety net |
| `leaves` | the last log in the list is in order when the player is switched off or another system comes next: the boot program has nothing to write, and that system reads all of it right |
| `in_a_row` | the power goes away at the end of a block, and then up to seven times in a row while the boot program starts, before this system gets its turn |
| `second` | the boot program takes the block of a log for a bad one, and leaves it out: see [above](#a-log-of-our-own-that-looks-like-a-bad-block) |
| `too_long` | chips that say nothing any more: a look ends by itself, and says where. With twenty blocks like that the storage is only read, with five it is used |

After every start all blocks are accounted for, the disk must have kept its size, and what was saved is compared.

How long a part goes on is counted in what the model has read, not in seconds, and each part has its own random numbers. So the same seed always gives the same story, on a busy
computer as well, and `PARTS=dying,nearly tools/test_store.py os/a02os.elf BOOTRECORD SEED SECONDS SHAPE` repeats one part of it exactly (`dying cut` is the one with power cuts). A part that breaks off is a failure,
and the others go on.

## What can still go wrong

- **Two cuts.** The power goes away with one of the first two pages of a new block, a few milliseconds for every 8 MB, and then again while the
  boot program writes its own list in the next start, about 20 ms for each file that was open. A chip with a reserve loses nothing. In one
  without, the disk gets smaller, with the loss described above. If the block of a list has just died, one cut is enough: no list is valid then, and the power goes away with one of the
  first two pages of the block that is to take its place, a few milliseconds in the life of a chip. An empty battery does not lead there: without a cable the boot program
  switches off below a battery reading of 683, before it looks at the storage.
- **A list's block dies while the boot program writes into it.** It never looks whether a page was taken. If that was the list of the firmware image, the
  first part of the map, or the directory that names them, all in the first chip, it waits for ever, with the original system as well. It writes there only when it
  makes the lists anew, after a power cut, so this is rare: but nothing here can prevent it. With the [safety net](#only-with-the-safety-net) the
  player then goes into USB recovery by itself. Without it nothing would start any more. The same can happen if the power goes away in the 30 ms in which
  this system puts such a block aside.
- **The block of the list of logs dies, and the power goes away several times in a row** in the starts after that, each time right behind the boot program. Then only a note in the directory says that this system
  has written last. After more than five times, or if the block of the directory gets full in just these starts and the boot program empties it, nobody knows any more, and the storage stays closed with -2. Nothing is lost,
  and everything can be read.
- **Once in the life of a chip**, one cut can be enough: with the second page of its directory, and of the first list and the first part of the map that the system
  changes in it. On a new player those come in the first start. Nothing protects them, as there is no empty block among the first ones yet. The same if the original system was used for
  long, and left none there. The block may look like a bad one then, and only a chip without a reserve loses anything by that. The next start that writes empties the block, unless the power goes
  away once more, while the boot program writes or while that block is emptied: then the chip has one block less to spare. The same if the power goes away
  while the only block with a list is emptied, because it was full and there is none to move to, and what is left of it looks like a bad one.
- **A block that takes nothing at all any more**, neither a page nor being emptied, in a chip without a reserve, or one that has used it up: from then on
  the storage is only read, and what is in that block may come back one day. The same if emptying it stops halfway and it looks like a bad one: then the disk gets smaller when the tables are
  made anew. And if a block and the log of the same piece both cannot be emptied there, the boot program may take them for a piece with a log beyond the end of the disk. No real block like that
  was ever seen here: what comes of a page that is written over another one is only known from the model.
- **A log that the original system has filled**, or the boot program with a table on its last page, stands beside its old block until the next start of
  this system has copied it. A cut within the 40 ms in which that is noted down leads to the third point above: one page of the storage may be damaged. If that is one of the directory,
  as with zeros in the memory that the boot program never sets, nothing on that chip can be read any more until a computer has put it in order. And
  what [the boot program has lost](#logs-that-the-boot-program-loses) and then emptied, before this system was there, nobody can bring back.
- **Another 16 KB of the original system's.** Its boot program writes the table of a log in order behind the last page, and goes on calling that log in order. If the original system
  leaves out the next page of the disk and writes the one after it before it is switched off, that table passes for the page that was left out. It reads it like that itself.
  And if it writes all pages of a piece anew, but not in order, it copies them into a new log that is full at once. Each page after that goes behind it, over the first page of the next
  block, whatever that holds, and is lost itself. This system never leaves such a log.
- **[Pages that share their cells](#pages-that-share-their-cells).** A cut while a page is written can make another one, written a moment before or long ago, count as it was before that. Which pages belong together no paper
  of these chips says. The model has two orders that are common: up to three pages apart, and up to six. [Updates](start.md#how-one-gets-onto-the-player) leave room for it: `tools/test_writer.py`.
- **While a computer copies songs**, up to 64 KB that it takes for saved are still in the player's memory, for a moment. A fault or an empty battery
  loses them. Pulling out the cable does not.
- The boot program itself neither looks whether its pages were taken nor keeps the order above.
