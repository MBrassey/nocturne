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
| `cable_tick()` in `main.c` | the question when a cable goes in: `power_choose(P_COPY)`, a page of the power menu |

**Nothing waits for the cable.** `usb_work()` takes a step and returns. Transfers queue up, up to eight in each direction, and `pipes()`
starts the next one whenever `wdt_feed()` is called: while the flash or the card is busy with one page, the page before or behind it goes
over the cable. Three of the controller's four FIFOs are in use, two of them for what goes to the computer.

**Pages.** Four pages of 16 KB, as large as those of the flash, are a small cache. A page that is complete is written at once, one with
gaps after 60 ms of silence, after 1.5 s, or when more than two of them wait. Into the flash a page always goes whole: what is missing is
read first. Somebody who reads on for the third time gets the next two pages from memory.

**When is something written?** A write is answered as soon as its data have come. They are in the storage a moment later, also if the cable
is pulled out, as the player has a battery. If that goes wrong, what was cached is forgotten, so that the computer sees what is really
there, and nothing more is taken: every further write fails, and so does every `SYNCHRONIZE CACHE`, until the drive is ejected or the cable
comes out. An error that is told once would reach nobody, for Linux repeats a command after a write error, and that would go well. If the
built-in storage can only be read from then on, writes are answered with "write protected", which Linux does not repeat: the program that
writes gets an error from its next `fsync()`. The page says "Not all saved" until the cable is in again, and then counts from the beginning
(`traffic.failed`). `SYNCHRONIZE CACHE`, "allow removal", eject and writes with FUA are answered when everything is in the storage.

**Blocks.** The built-in storage has a file system with sectors of 1024 bytes, so its drive has blocks of 1024 bytes (`twice`), and the
card of 512. A page of the flash does not begin with a block of the drive: `shift`.

**Commands:** test unit ready, request sense, inquiry, mode sense (6, 10), start/stop, prevent/allow removal, read format capacities, read
capacity, read and write (10, 12), verify, synchronize cache. Anything else is refused with "invalid command"; after a wrapper that is
none, nothing but a reset is heard, as the standard says. How much a command moves and what the wrapper announces may differ: all thirteen
cases end with the status that the standard asks for.

**Coming and going.** The program takes the player off the bus for 0.3 s and comes back with another description: another class, version
`VERSION`, a serial number made of the file system's number and the size. A card may be taken out and put in: "no medium", then "medium
may have changed". An ejected drive is there again after the cable was out.

**When may the cable come out?** Linux, macOS and Android say when they mount and unmount (prevent/allow removal), Windows only some
seconds after the last write. So `drive.held` and `drive.open` are looked at together with how long nothing has moved: `plugged()` in
`usbapp.c`.

**When the controller does not go on.** Everything that is under way ends when the computer resets the bus or the drive, or chooses a
configuration: `stop()` switches the DMA off and on, as [nothing else ends a transfer](usb.md#what-no-description-says), empties the
FIFOs, and looks whether that has worked. If it has not, if the DMA does not bring a request, or if a computer that has begun afresh is
not heard for two seconds, the player leaves the bus and comes back as if it had just been plugged in (`away()`): at once while the bus is
being reset, else after six seconds. Then the computer finds it after one second, or after nine.

**No command is lost, and none is carried out twice.** A computer may give up on a request of the control pipe just when the answer is on
its way into the FIFO. That waits for ever then, and the DMA with it, until its switch frees it. But whatever else is under way at that
moment [is lost, though the controller says that it has come](usb.md#what-no-description-says): a real player carried out the command
before once more. So:

- The DMA does one thing at a time. A request waits until the drives' transfer is over, and no transfer begins while a request waits
  (`pipes()`, `usb_answer.later`). Nothing else is under way then when the DMA has to be freed.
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

A computer may have the drives for a whole night. The Clock needs the place of the program that serves them, so with it they would be gone.
Therefore the page of Copy files rings by itself, and the computer does not notice anything.

- `usbalarm.c` is a part of its own (`NOCCOPY1APP`). It is read when the drives begin, as nothing can be read from the storages later, and
  lies behind the second page. What rings, how loud, and what becomes of the alarm is in `ringing.h`, which the Clock uses as well.
- `chime.c` needs 18 KB for its sound. That is the place of one of the four pages: `usb_lend()` takes it out of use as soon as nothing is
  on its way to it or from there. If nothing has moved for five seconds, as the computer sleeps in the middle of a transfer, it does not
  wait any longer, and the computer has to begin again (`refuse()`).
- While it rings all buttons belong to it, also locked ones, and any of them ends it. If nobody answers it is put off, as in the Clock.
- If the drives go while it rings, the Clock opens and rings on. If nobody has answered, the Clock opens afterwards and tells it.
- The Clock's file cannot be written meanwhile. `alarm_told()` puts right in there whether the alarm is still on, when the drives have
  gone.
- `app_busy` is 2 while something is being copied and for 30 seconds after that, and 3 otherwise: then the sleep timer may switch the
  player off, but the Clock leaves alarms alone. If `usbalarm.c` could not be read it is 1 instead, and an alarm ends the program.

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
| the program | 10,664 bytes of the 10,752 that programs have, and 692 bytes of variables |
| what happens when it begins and when it ends | 636 bytes, a file of its own in the firmware image (`NOCCOPY0APP`), read to where all pictures are made: `BEGINS` in `usbapp.c` and `usbdisk.c`. If it cannot be read, the program ends with "Can't open: try again" |
| what rings | 2,480 bytes of the 2,560 behind the second page |
| always in memory | less than 500 bytes of code. There are 412 bytes less of variables than before, as a gap was closed |
| pages | `codec_place`, `codec_mem`, `shared_buf`, and `more_buf` together with `song_in` behind it (`link.ld` sees to that) |

## Tests

| In `tools/test.sh` | |
|---|---|
| `host` | `os/host/usbdisk_test.c`: `usbdisk.c` against a model of the controller (`usbhw.c`) and a computer that asks everything it may and much that it may not: the thirteen cases at both speeds, copying as Linux, Windows and macOS do it, resets and pulled cables at any moment, storages that fail or are locked, ejecting, an alarm that takes a page away, a program that gives up on its requests at the worst moment, a controller that does not stop, hangs, hears nothing or loses what it says has come, and 400 pieces of nonsense, after each of which everything has to work again. A copy tells whether the contents are right; it must be as fast as the flash and the card are |
| `drive` | `sim/drive_test.py`: the program in the simulator, at a computer (`sim/pcdisk.c`) that copies real file systems with songs on both drives. Pulled out at any moment, asleep, restarted, ejected, the card taken out, an alarm, the power menu; at the end the songs must be there, `fsck` must be content, and the player must play them |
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
happen after nonsense.

Seen there: 480 Mbit/s; 31 files with 108.6 MB from the built-in storage came over the cable twice with the same contents, at 2.4 MB a
second.

Still to be seen: the card, writing to either drive, a computer with Windows and one with macOS, a phone, a television, a computer that
goes to sleep while the player is plugged in, and a cable that is pulled out while something is copied. So far these have only been tried
with models of them.
