# The player as a drive

- [How it works](#how-it-works) · [An alarm meanwhile](#an-alarm-meanwhile) · [For programs on the computer](#for-programs-on-the-computer) ·
  [Memory](#memory) · [Tests](#tests) · [On a real player](#on-a-real-player)
- What it does: [the manual](../MANUAL.md#copy-songs-and-other-files). What else goes over the cable, and how the controller behaves:
  [USB](usb.md)

## How it works

| | |
|---|---|
| `usbdev.c` | the controller's first pipe, always in memory: what the player is, and the requests below. `usb_drive` hands every other request to the program |
| `usbreg.h` | the controller's registers by name |
| `usbdisk.c` | the two drives: "bulk only" mass storage with two units, of the system's own storage (`OWN_DRIVE`, 0) and the card (`CARD_DRIVE`, 1) |
| `usbapp.c` | the program (`APP_USB`, `alone`): what is on show, and when it ends |
| `usbalarm.c` | what rings meanwhile |
| `cable_tick()` in `shell/cable.c` | the question when a cable goes in: `power_choose(P_COPY)`, a page of the power menu |

**Nothing waits for the cable.** `usb_work()` takes a step and returns. Transfers queue up, up to eight in each direction, and `pipes()`
starts the next one whenever `wdt_feed()` is called: while the flash or the card is busy with one page, the page before or behind it goes
over the cable. Three of the controller's four FIFOs are in use, two of them for what goes to the computer.

**Pages.** Four pages of 16 KB, as large as those of the flash, are a small cache. A page that is complete is written at once, one with
gaps after 60 ms of silence, after 1.5 s, or when more than two of them wait. Into the flash a page always goes whole: what is missing is
read first. Somebody who reads on for the third time gets the next two pages from memory.

**When is something written?** A write is answered as soon as its data have come. They are in the storage a moment later, also if the
cable is pulled out, as the player has a battery. If that goes wrong, or a card says at the end of a long transfer that not all is there, what
was cached is forgotten, so that the computer sees what is really there, and nothing more is taken: every further write fails, and so does every `SYNCHRONIZE CACHE`, until the drive is ejected or
the cable comes out. An error that is told once would reach nobody, for Linux repeats a command after a write error, and that would go
well. If the built-in storage can only be read from then on, writes are answered with "write protected", which Linux does not repeat: the
program that writes gets an error from its next `fsync()`. The page says "Not all saved" until the cable is in again, and then counts from
the beginning (`traffic.failed`). The built-in storage takes nothing more until the player starts anew. As long as a computer is there it never
does that by itself (`store_tick()` in `shell/storages.c`). When the cable goes in again and something is to be copied, that start comes first: the
program ends at once (`store_first()`), and after the start the question at the cable leads back to it. For both storages it is the same to do: reconnect the player, and copy the last files again.
`SYNCHRONIZE CACHE`, "allow removal", eject and writes with FUA are answered when everything is in the storage. Linux and Windows send the
first of them only to a drive that says it has a write cache. The page about that (`MODE SENSE`, page 8) does. macOS never asks a drive whose
medium can be taken out, and never sends it one: there the last word is the eject.
A power cut can still take the last pages of the built-in storage until a little more is written behind them (store.md). `settle()` has that done
with each of these commands, when the program ends, and by itself a second after the last write (`KEPT_MS`), for computers that never ask. Until
then the page does not say that the player may be unplugged.

**Blocks.** The built-in storage has a file system with sectors of 1024 bytes, so its drive has blocks of 1024 bytes (`twice`), and the
card of 512. A page of the flash does not begin with a block of the drive: `shift`.

**Commands:** test unit ready, request sense, inquiry, mode sense (6, 10), start/stop, prevent/allow removal, read format capacities, read
capacity, read and write (10, 12), verify (it reads the sectors, and compares nothing), synchronize cache. Anything else is refused with "invalid command"; after a wrapper that is
none, nothing but a reset is heard, as the standard says. How much a command moves and what the wrapper announces may differ: all thirteen
cases end with the status that the standard asks for.

**Coming and going.** The program takes the player off the bus for 0.3 s and comes back with another description: another class, version
`VERSION`, a serial number made of the file system's number and the size. A card may be taken out and put in: "no medium", then "medium
may have changed". An eject that comes before the computer has heard that still says if something was lost with the card before. An ejected drive
is there again after the cable was out.

**When may the cable come out?** Linux, macOS and Android say when they mount and unmount (prevent/allow removal), Windows only some
seconds after the last write. So `drive.held` and `drive.open` are looked at together with how long nothing has moved: `plugged()` in
`usbapp.c`.

**When something does not go on.** Everything that is under way ends when the computer resets the bus or the drive, or chooses a
configuration: `stop()` switches the DMA off and on, as [nothing else ends a transfer](usb.md#what-no-description-says), empties the
FIFOs, and looks whether that has worked. If it has not, or if no answer gets into its FIFO four times in a row, the player leaves the bus and
comes back as if it had just been plugged in (`away()`): at once while the bus is being reset, else after six seconds. Then the computer finds
it after one second, or after nine. If a computer that has begun afresh is not heard, [USB begins again by itself](usb.md), as at any other time.

A transfer may also stand still because the computer does. After five seconds the page says "One moment" instead of "Copying"
(`traffic.stands`), and if the cable comes out then, "Not all saved". After 70 seconds, which is longer than any computer waits for a
command, the player leaves the bus by itself and comes back. A computer that sleeps has all the time it wants, unless it has gone to sleep in the
middle of a command: none that wants its answer does that, so it is given 30 seconds. More likely the plug has no contact any more, although
there is still a current.

**No command is lost, and none is carried out twice.** A program on the computer may give up on a request of the control pipe at any moment.
If an answer is just on its way into the FIFO, that waits for ever, and the DMA with it, until its switch frees it. And what comes from the
computer at that moment [may be something old](usb.md#what-no-description-says): a real player carried out the command before once more, and
it got a command in place of the first sector that was to be written. So:

- The processor reads the requests itself, and the DMA does one thing at a time. A request waits until the drives' transfer is over, and no
  transfer begins while a request waits (`pipes()`, `usb_answer.later`). Nothing else is under way then when the DMA has to be freed.
- Whenever the computer gives up on a request, whatever is just coming from it is in doubt (`usb_answer.doubt`, `open_to_doubt()`): it is
  thrown away, and the computer has to say it once more (`refuse()`). For the same reason a command is answered 20 µs after it has come at
  the earliest. What has begun to go to the computer by then is beyond doubt, and nothing disturbs it, however often others give up.
- A command stays in the FIFO until all of it is there, and what was in memory before is cleared first (`fetch()`). If one is lost all the
  same, there is nothing in its place, and never the one before.
- A computer may take no notice of a transfer while it waits for an answer. When nothing has moved for 40 ms its request is answered all the
  same. If the DMA has to be freed then, nobody knows what has arrived: all of it is void, and both endpoints are halted until the computer
  has reset the drive. Then it says everything once more (`refuse()`).
- No command is taken in before the last answer has gone. So the queues cannot run over, whatever a computer asks for without fetching it.

The player counts how often it had to free the DMA, and how often it told the computer to begin again (`troubles()` in `tools/usb.py`). The
numbers that commands have ("tags") do not help: some computers give all of them the same one, as TinyUSB and ST's USB host library do.

**What is on show.** `picture()` says the same as `words()` below it: what is there shines, what is away is pale, and the cable lies between
them in one piece or in two. Light runs along it with the files, also while the computer is looked for. On the computer's display is what
comes next: a folder, the sign for ejecting, a check mark. The name of the page never moves; below it is room for three lines.

**Looking for a mistake.** The player remembers the last 48 events at its drives: when, what, and the controller's registers at that
moment, and each command as it came (`note()` in `usbdisk.c`). `tools/player.py state` prints them while the drives are there, and
`tools/drivetest.py` does it after each test that fails. They lie at `0x12f000`, behind the first page, together with everything small
that goes over the cable: the controller does not write where the program's variables are.

## An alarm meanwhile

A computer may have the drives for a whole night. What rings elsewhere (`ringapp.c`) needs the place of the program that serves them, so
with it they would be gone. Therefore the page of Copy files rings by itself, and the computer does not notice anything.

- `usbalarm.c` is read before the drives begin, as nothing can be read from the storages later, and stays until they have gone. It lies
  behind the last page, in one part with what answers the computer. The songs cannot be read either, so the tune of that alarm rings, or
  First light if it has a song.
- `look_ahead()` in `usbapp.c` reads the alarms before the drives are there, and notes all times of the next seven days (`struct ahead`):
  when, how loud, which tune, how long it rests. What has rung moves on by a week, so it does not matter how long the computer has the
  storages. One that was put off has a place of its own, and one that only the clock's registers know stays there. The rules are
  [those of all alarms](clock.md#the-rules-of-the-alarms).
- `chime.c` needs 18 KB for its sound. That is the place of one of the four pages: `usb_lend()` takes it out of use as soon as nothing is
  on its way to it or from there. If nothing has moved for five seconds, as the computer sleeps in the middle of a transfer, it does not
  wait any longer, and the computer has to begin again (`refuse()`).
- While it rings all buttons belong to it, also locked ones: any of them for later, Back or Play held for a second for off.
- If the drives go while it rings, `ringapp.c` opens and rings on, also when others have rung here before: `alarms_told()` leaves the one
  that nobody has answered yet in the clock's registers. If nobody has answered, that tells it afterwards; of a timer the Clock
  does.
- The file of the alarms cannot be written meanwhile. When the drives have gone, `alarms_told()` notes there what has become of them. The
  clock's registers know it all the time. If the computer has put another file there, as from a copy of the player's storage, that one counts:
  what was put off is noted in it only if it has that alarm, too. If not, it comes again from the clock's registers, and then the new file counts.
- `app_busy` is 2 while something is being copied and for 30 seconds after that, and 3 otherwise: then the sleep timer may switch the
  player off, but `clock_tick()` leaves alarms alone.

## Cut off in the middle

When the cable comes out while a computer writes, it has put down names, files and the table of what is taken in any order. So a name may be
there that leads to clusters which are still free for the table. That is worse than a damaged song: the next recording gets the same
clusters, and whoever deletes the damaged song later frees them. Then the recording after that is written over the first one. If that was
the first of all, the folder of the recordings lies there, and none of them is left. On a card it came like that every time.

Therefore `close()` in `usbapp.c` calls `f_claim()` (`claim.h`) for each drive that a computer had written to and not ejected when it was gone,
also if it came back afterwards. That is before anything else is written there: no settings, no list, no folder. Only "free" becomes "taken":

| What leads to something free | What becomes of that |
|---|---|
| FAT: a name, or a link in the table | the end of a chain, in both tables |
| exFAT: a name, and the file lies in one piece | all of it is taken, in the map |
| exFAT: a name, and the file has links in the table | its links count as far as the file is long, and as long as they lead to something free, or are its own all the same. The file ends there, and that is written before, unless another one that has this cluster, too, goes on by the link. So whoever deletes it frees nothing that is another's |
| FAT: the name or the chain of a folder | the same. If old data lies there, as nothing of the folder has arrived yet, the cluster is emptied before, from the first sector on that cannot belong to one; if that is its beginning, it becomes an empty folder with the right `.` and `..` |

- The last one is the only thing that is ever written outside the tables. It needs all of this: the table says that the cluster is free, what
  lies there cannot belong to a folder, and no other name and no other link leads there. Without it a computer that repairs the card later
  would take old data for names, and be led into the files of others. It is emptied before it is claimed.
- What is taken already stays as it is, whatever it may be. A name that leads outside the volume is left alone.
- There is one exception, on exFAT. Two files have the same clusters if a song was deleted, a new one came to its place, and the old name is still
  there, or the map is still the old one. Then one of them has free clusters, and behind these some that are taken, as the other one has them.
  Nobody can say which of the two is old. If all were claimed, whoever deletes the old one would free what the new one has. As it is, the
  player's deleting ends at the first cluster that is free, and the other song stays whole. So such a file stays as it is, the last free cluster
  before the taken ones is claimed for nobody else either, and what is recorded next goes behind all of it, until the player is switched off.
  To see whether the taken ones are the file's own, all names are read once more. That happens only if there is a file with free clusters and
  taken ones behind them, and it takes as long as the first time.
- Old data is not followed: a folder on FAT whose place is free has to begin as one, and a sector in which something cannot be an entry is
  passed over. On exFAT each name has a sum. Only the entries of an older folder in the place of a new one look as if they were its own;
  nobody can tell them apart.
- Where only the beginning of a folder is missing, and the table knows its place, the names further on count: everybody sees them, and may
  delete them. Nothing is emptied there, as its links may be another's.
- The first read or write that fails ends it, without a word. A drive that can only be read gets none of it.
- If the power goes in the middle, nothing is worse than before. What is left then stays as it was.

The table is read once, in large pieces and from its end on. Then it is known where something is free, and which links lead there. Each folder
is read to its end before those in it. What may be free is looked up at the end, in the order of the table. With 1 ms for each access to
a card and 60 us for each sector that takes:

| | 200 files | 2,000 | 10,000 |
|---|---|---|---|
| a card with 32 GB, FAT32 | 1.5 s | 1.8 s | 3.4 s |
| one with 64 GB, exFAT | 0.1 s | 0.4 s | 2.0 s |
| one with 8 GB and clusters of 4 KB | 1.5 s | 1.8 s | 3.4 s |
| the built-in storage | 0.1 s | 0.5 s | 2.0 s |

Somebody stands there with the cable in the hand. So it looks for nothing more after 4 s, and does nothing more after 5: a damaged
storage may lead in circles. The page says "One moment" meanwhile. After 0.3 s a light runs along the upper edge, as always when something
takes longer, and a button that is pressed counts afterwards.

One thing remains. If two names lead to the same clusters and one of the two files is damaged, whoever deletes the damaged one frees what the
other one has, and the next recording may be written over it. That happens when a deleted song still has its name and a new one lies in its
place. It was so before, and nothing on the storage says which of the two is the old one.

A card that is pulled out of a computer's own reader comes as it is.

## For programs on the computer

A running Nocturne shows its drives when a program asks for them, and goes back afterwards, without anybody at the player:

```python
import usb  # tools/usb.py

with usb.drives() as found:  # raises usb.Problem, with a sentence for the user, if it cannot be now
    for d in found:          # d.name "storage" or "card"; with Linux also d.device "/dev/sdb", d.size, d.block, d.writable
        ...                  # mount, copy, sync, unmount
# here the player runs as before, and has read its storages afresh
```

By hand: `tools/player.py drives`, `tools/player.py drives off`, and `tools/player.py state`, which works in both states and says which
storages there are, which of them can be written, and what has become of the last request.

| Request | Type, number | Value | |
|---|---|---|---|
| read | `0xc0`, `0x52` | address, low and high half as value and index | up to 512 bytes of the player's memory |
| button | `0x40`, `0x4b` | `KEY_*` | as if somebody had pressed it |
| **drives** | `0x40`, `0x44` | 1: show them, 0: go back | below |
| recovery | `0x40`, `0x47` | `0x4f4e`, index `0x5452`, or one more: at once | the player goes to USB recovery |

What becomes of a request is in the second byte of the state's word `usb` (`struct tele`), `USB_*` in `usbdev.h`:

| | |
|---|---|
| 2, 3, 4 | not now: an alarm rings, something is being recorded, or a program must not be interrupted (`app_busy > 1`) |
| 5 | the drives are there because a program wanted them |
| 6 | they are about to go |
| 7 | not seen to yet |

- It opens from any screen and from the dark. Music stops, and "Continue your song?" comes afterwards.
- A player that only looks switched off at the cable starts first, and forgets the request: ask again. `drives()` does that.
- It goes back with value 0, when both drives are ejected, when no drive has been in use for 30 seconds, and when the cable comes out. So
  keep one mounted while something is converted.
- Value 0 does not wait for the computer: unmount first. What the player has received by then is saved. It also ends drives that somebody
  has opened at the player.
- Do not switch the port off (`udisksctl power-off`): the player would be gone until somebody pulls the cable.

## Memory

| | |
|---|---|
| the program | 10,676 bytes of the 10,752 that programs have, and 3,140 bytes of variables |
| what happens when it begins and when it ends, with the next times of all alarms, and the four folders on a storage that has none of them | 2,920 bytes of 5,120, a file of its own in the firmware image (`NOCCOPY0APP`), read to where all pictures are made: `BEGINS` in `usbapp.c` and `usbdisk.c`. |
| what a drive needs that was [cut off in the middle](#cut-off-in-the-middle) | 4,388 bytes of 5,120, read to the same place afterwards: `NOCCOPY2APP`, `claim.h`. It works with three of the pages: a part of the table, a bit for each group of clusters, and two lists |
| what stays as long as the drives are there: what the computer asks through the control pipe (what is there, how many drives, begin afresh), and what rings (`usbalarm.c`) | 3,920 bytes of the 5,632 behind the last page, `NOCCOPY1APP`: `ASKS` in `usbdisk.c`, and all of `usbalarm.c`. It is there from before `usb_begin()` until after `usb_end()`. If this one or the one above cannot be read, the program ends with "Can't open: try again" |
| always in memory | less than 500 bytes of code. There are 412 bytes less of variables than before, as a gap was closed |
| pages | `codec_place`, `codec_mem`, `shared_buf`, and `more_buf` together with `song_in` behind it (`link.ld` sees to that) |

## Tests

| In `tools/test.sh` | |
|---|---|
| `host` | `os/host/usbdisk_test.c`: `usbdisk.c` against a model of the controller (`usbhw.c`) and a computer that asks everything it may and much that it may not: the thirteen cases at both speeds, copying as Linux, Windows and macOS do it, resets and pulled cables at any moment, storages that fail or are locked, ejecting, commands that are too short or too long, a computer that takes its time, an alarm that takes a page away, a program that gives up on its requests at the worst moment, a controller that does not stop, hangs, hears nothing or loses what it says has come, and 400 pieces of nonsense, after each of which everything has to work again. A copy tells whether the contents are right; it must be as fast as the flash and the card are. `usbdisk_test TIMES SEED 2/4` runs the second quarter of the scenes. `usbcard_test.c`: `usbdisk.c` on the real driver of the card (`sd.c`) and the models of both controllers (`usbhw.c`, `sdhw.h`). A computer copies, and meanwhile the card is knocked, loses its supply, is pulled out and put back, exchanged, worn out, or has errors on its wires, and the cable comes out: what was called well must be in the card, what is not there must have been said, and nothing may get into another card |
| `drive` | `sim/drive_test.py`: the program in the simulator, at a computer (`sim/pcdisk.c`) that copies real file systems with songs on both drives. Pulled out at any moment, asleep, restarted, ejected, the card taken out, an alarm, the power menu; at the end the songs must be there, `fsck` must be content, and the player must play them |
| `monkey` | `sim/monkey_test.sh`: random buttons, also at a computer that comes and goes, sleeps, ejects the drives, begins afresh and writes anywhere. What it was told to be written must be there |
| `claim` | `sim/claim_test.py`: what becomes of a storage that was [cut off in the middle](#cut-off-in-the-middle). A computer copies, moves, deletes and replaces files on storages of every kind, and only some of its sectors arrive, in the order of one of the systems or in any. What has to be taken is worked out without our code; not a cluster more may be, and nothing else written. Every file that could be read stays the same, `fsck` finds nothing that it did not find before, a second time nothing is written. Any single write may be the last one. Then damaged storages, links in circles, slow cards, and how long it takes |
| `usb` | `sim/usb_test.py`: what `usbdev.c` answers |
| `drives` | `tools/test_drive.py`: the finished system in an emulator. `tools/drivetest.py` and `usb.drives()` run against it as against a real player; the cable is pulled out in the middle of writing, and every sector that the player had confirmed must be there. An alarm rings while songs are copied: that has to go on, the sound must have no gap, and afterwards the file of the Clock must be right |

## On a real player

`tools/drivetest.py` tries all of it on a player with this system installed, at a computer with Linux: no file window may be open on its
drives. It presses the player's buttons itself, says for each step whether it went as it should, keeps a log in
`~/.local/share/nocturne/player`, and leaves the player in its menus.

- `tools/drivetest.py` **only reads.** It compares what comes over the cable with what the player reads itself, measures the speed of both
  drives, asks what computers ask, breaks off transfers in every way, after which the computer must have the player again within three
  seconds, and gives up on requests while the player answers them. If one of these fails it waits until the player is back, and goes on.
- `tools/drivetest.py write` also writes, into a new folder `Nocturne test` on every drive that can be written. It compares it and deletes
  it.
- `tools/drivetest.py [write] NAME...` does only the tests that have this in their names, for example `"given up" "broken off"`. If none
  of them has it, it lists them all.

Behind each result it says how often the player had to free its DMA, and how often it told the computer to begin again. That may only
happen after nonsense, and with a program that gives up on its requests all the time while files flow: then a command comes just at such a
moment now and then (10 of 145 times in this test, one in a hundred in the endurance runs), and has to be said once more.

Seen there: 480 Mbit/s; 31 files with 108.6 MB from the built-in storage came over the cable twice with the same contents. How fast it is, in MB
a second:

| | A card, 512 GB | The built-in storage |
|---|---|---|
| reading | 19.8 to 20.4 | 6.9 |
| writing, 1 MB with each command | 19.7 | |
| 120 KB, as Linux does it | 18.0 | |
| 64 KB | 16.4 | |
| 16 KB | 9.8 | |
| 4 KB | 6.8 | |

A file of 85 MB was on the card after 4.5 seconds, byte for byte. `sd_flow()` ([the card](storage.md#the-card)) keeps the transfer to the card
open for as long as the computer goes on where it was, and complete pages are written in the order in which they came.

Still to be seen: writing to the built-in storage, a computer with Windows and one with macOS, a phone, a television, a computer that
goes to sleep while the player is plugged in, and a cable that is pulled out while something is copied. So far these have only been tried
with models of them.
