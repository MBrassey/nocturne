# Large cards

- [A card to try with](#a-card-to-try-with) · [A real card](#a-real-card) · [What a listener waits for](#what-a-listener-waits-for) ·
  [Where the time goes](#where-the-time-goes) · [What follows a song](#what-follows-a-song) · [A folder on show](#a-folder-on-show) ·
  [The song goes on](#the-song-goes-on) · [Tests](#tests)

A card of 2 TB holds 200,000 songs. There is no memory for a list of them, not even for one folder: whatever is shown is read when it is
shown. This page tells how long that takes, and what keeps it short.

## A card to try with

`sim/big.py` writes a card into a file that has holes where nothing is, so 2 TB of it take 1.1 GB on the computer. After a quarter of a
minute 200,000 songs of 6,000 artists are on it, with tags, covers, playlists, 20,000 songs in one folder, names of 255 letters and folders
in folders:

```sh
python3 sim/big.py card.img photos=50000
python3 sim/big.py card.img size=1000 cluster=128 songs=20000 albums=3000 artists=2000 one=5000
```

The simulator takes such a card like any other. Four variables make it as slow as a real one: `SECTOR=225` (microseconds until the card has
found something), `SECTORS=23` (for each sector then), `WRITE=60`, and `CPU=140`, the time the processor needs to go through folders and to
compare names (nanoseconds from one jump of the program to the next; without it that takes no time). The first two were measured on the player
with a card at 48 MHz. One that can only do 24 MHz takes 285 and 44, and with these all limits have to hold (`clock=48` for the others). With `OVER=FILE` what is written goes
only into that file, so that many can use one card at the same time.

## A real card

What a card needs for a short write no data sheet tells, and it may be a hundred times as long as for a read. The player measures it:

```sh
python3 tools/player.py try card 3
```

With the card in, the player has to run first: the computer asks it which card that is, and you whether it is the right one. Then the player
restarts, and at the end of the run it measures with its own clock (`card_times()` in `trial.c`): the start of the card, its first file of 4 KB, a
new folder, 50 times 4 KB one after the other, as a recording is written, 50 times 4 KB with each of them saved at once, as a note is, and how
long all of that takes to be read again. Then it deletes the files and the folder, starts the card once more, looks whether they are gone, and counts
the free space as it did before. The computer prints all this, and says so if anything is not as it was.

With a locked card, or while a computer has the player's drives, it does not even begin. Nothing at all is done if another card is in by then, or if
there is something called `A02TRY` that is not from such a trial. One that was cut short, as the cable or the card was pulled out, may leave
`A02TRY.TMP` or the folder `A02TRY`. The next one deletes them first.

## What a listener waits for

`sim/big_test.py` does with such a card what somebody does with the buttons, and writes a table:

```sh
FULL=1 python3 sim/big_test.py                    # makes the card, too
FULL=1 python3 sim/big_test.py card=card.img Next # that card, some of the scenes
```

"after" is the time until what was asked for is there. "still" is the longest time in which the player worked and neither looked at its
buttons nor changed anything on the display: whoever holds it then takes it for broken. That must not be more than half a second, and is 0.3 s, as
[a light](design.md#when-the-buttons-have-to-wait) runs along the upper edge then. "busy" is the same without that light. "silent" is the longest gap in the sound.

## Where the time goes

A folder of 20,000 songs has 3.2 MB of entries: a name of 40 letters takes five of them on exFAT. Reading them takes a card 0.5 to 0.8 s.
The processor needs as long again, and before the following it needed four times as long:

- **Names in order** (`name_cmp()`): letters that are the same are passed quickly, and `g_letter()` gives a plain letter without asking the
  tables for accents. Half of the time to open a folder went into that.
- **An entry into a name** (`load_xdir()`, `xdir_sum()` and `get_fileinfo()` in FatFs): four bytes at a time, and a short way for plain letters.
- **Finding a name** (`dir_find()`): FatFs looks for each part of a path from the top of its folder. On exFAT each entry has a sum of its name, and
  only one with the right sum is unpacked. A damaged entry in front of it is no longer the end of the search.
- **Finding it again**: a song, its folder among thousands, the list of favorites. FatFs remembers four places (`found[]`), and looks there
  first. It never trusts that they are still right, so nobody has to forget them when something changes.
- **What lies beside it**: files that are opened together mostly lie together in their folder. So a name whose place is not known is looked
  for a little before the last one that was found in the same folder, and only then from the beginning. With 20,000 songs outside of all
  folders, on a card at 24 MHz, Find music opened its five files in 0.9 s instead of 3.9.

Find music does not look through folders before it shows something: its lists come from files that are sorted, and on a card of 200,000
songs any page of them opens in an eighth of a second ([Large collections](library.md#large-collections)).

The table of used clusters is what else can be long: on a card of 2 TB with clusters of 128 KB it has 3,700 sectors, and FatFs looks for the
first free one from the beginning. Eight that are in use are passed at once, and free ones are counted 32 at a time.

The table of FAT32 has 32 bits for each: 480,000 sectors with clusters of 32 KB. The card itself says where to look first, but some devices do
not write that down, and some leave it as it was when the card was empty. So after each 128 sectors without a free one `leap()` (`fs.c`) looks at
64 places evenly over the card, too, each time in the middle between those of before, and the search goes on at the first that is free. On a card
of 2 TB that is 99 percent full it finds room in 0.2 s, where it took a minute.

The cluster of a new folder has to be wiped before anything leads to it: on a card of 2 TB, as it is sold, that are 1,024 sectors, and "Copy
files" makes four folders on an empty one. FatFs writes two sectors at a time, as its window has room for a sector of the built-in storage, and
those are twice as long. The song reads on between them. Files does not wait for that: it wipes the beginning, and the rest in pieces while it
goes on ([Files](files.md)).

## What follows a song

A song begins as soon as its own file is found. Everything around it needs a look at each entry of its folder, 1.7 s for 20,000 of them, so that is
done beside the song, in pieces of 20 ms with a pause as long after each (`look_around()` in `shell/playing.c`, `around_on()` in `library.c`). One pass finds:

- the number of the song in its folder, and how many there are. The title line shows it then;
- the one that follows and the one before it. Their names lie where the words of a song are read to (`lyrics_lent`), as these are not read
  before the pass is over;
- where 8 to 16 songs are, spread over the folder. From the nearest one a shuffled song is counted off;
- whether the song has lyrics.

Next, Previous and the end of a song then look at one entry whose place is known (`pick()`). Its name has to have the right sum, or all is looked up
once more. What was found holds for this song only, and only until something is written, deleted or copied (`store_rev`). A folder of up to 300
songs is through before the song begins.

- **A button does not wait for the pass.** If it is Next, the rest of the pass is done at once, and after 0.15 s the page shows "..." in place of
  the title.
- **Never two passes at once.** While this one goes on, the Library waits with its own.
- **A read that fails** makes all open files and folders invalid, also if it was one of the song's own. Then the pass opens the folder again and goes on at
  the entry where it was. From the start on it would never get through on a card that fails now and then. Only if the same place fails twice in a row,
  the rest of the folder is left out.
- At the end of a folder nothing has to be read any more. So `folder_on()` asks whether the card is still there before it goes on to another folder.

## A folder on show

What reads a folder for the list is a part of its own (`AT_LIST`, 2.4 KB). `folder_go()` loads it into the drawing buffer each time. What reads a playlist
works in the same buffer: so which of the playlists on show have songs that are there is looked up afterwards (`folder_rest()`), and only for these.

In front of each name on show stands the place of its entry in the folder (three of the five bytes of `KEY`). Before a song, a folder or a playlist
is opened by its path, `folder_soon()` tells FatFs that place, so its name is not searched for among thousands.

**At the top** Music and Photos also show the folders beside their own, if there is something for them in it, down to three folders
deep (`shown()`; the shelves of Videos and Books have the same rule in `shelf.h`). On a card with the folders of 300 artists that question
takes the most time. So each of them is opened where it lies, without its path (`f_found()`), and the folders inside it get 40 looks at
most, all together 120. One in which 40 looks found nothing has none. Once all looks are used, a folder counts as what most of those before
it were that have folders in them, and if nothing is known it is shown. Music asks no more once 64 more of them had songs than had none.
300 artists make Music open 0.2 seconds later, the others 1.3; with 30 artists of three albums each it is 0.4 (in the simulator, with a
usual card).

## The song goes on

A song has two to four tenths of a second in memory. Whoever reads files lets it read on between two of them (`player_fill()`), but one call
of FatFs may take seconds here. So FatFs itself calls `turn()` (`fs.c`) between two sectors where it can take long: going through a folder,
looking for a free cluster, counting them, wiping the one of a new folder. That is safe there: what the song's reading takes away is only the
window, the one sector that FatFs keeps in memory, and the next thing FatFs does is to load it, or to wipe it. The names it looks for stay
where they are, as reading an open file needs none.

It has a price, though: the sector is read once more, and with it the seven behind it that `diskio.c` had in memory. If the song read on at each
name, a folder would need the card many times as often, and so would the song. A studio recording at 1.5x on a slow card had no time left
for that, and was silent for some milliseconds. So `player_turn()` lets it read on 16 ms after the last time at the earliest, and then the folder
waits until the song has all that there is room for, 0.3 s at most.

A recording is written in `player_fill()`, which would change what FatFs is just going through. While one runs, `turn()` does nothing.

## Tests

- `sim/big_test.py`, without `FULL` with 16,000 songs, on a card of 2 TB as it is sold: exFAT with clusters of 512 KB. 1.3 TB of something else lie in
  front of them, so all they need is in sectors with numbers from 2^31 on, which no small card has. At its end the player measures cards as
  [above](#a-real-card).
- With `FAR=2400000000` in the environment what the image of any other suite holds lies behind that many sectors. Those that format a card, look at all
  of it, or need one without a list of partitions cannot do with that; of the others none may fail.
- `sim/around_test.py`: Next, Previous and deleting at any moment, also long before the pass is over, in folders of 1 to 500 songs on quick and slow
  cards; which song plays then, its number, and its lyrics.
- `sim/volume_test.py [seed] [steps]` lets our FatFs work on file systems of every kind, made by the computer's own tools: files and folders are
  made, changed, moved, found, listed and deleted in any order, also when there is no room any more, while two songs are read wherever
  `turn()` lets them. What is there afterwards is read without FatFs (`sim/fat.py`) and by `fsck.exfat` or `fsck.fat`. Volumes that are
  damaged on purpose have to come to an end at least. Three are cards of 2 TB, with clusters of 128, 256 and 512 KB, where all of that
  happens behind 60 to 99 percent of the card.
