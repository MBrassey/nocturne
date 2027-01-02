# USB

- [While Nocturne runs](#while-nocturne-runs) · [On the computer](#on-the-computer) · [The controller](#the-controller) · [Tests](#tests)
- [The player as a drive](drives.md) has a page of its own
- [USB recovery](start.md#usb-recovery) is another matter: it belongs to the chip, and needs no system

| File | |
|---|---|
| `os/src/usbdev.c`, `usbdev.h` | what a computer at the cable sees of the running player |
| `os/src/usbreg.h` | the controller's registers by name |
| `taken()` in `powermenu.c` | the question on the player whether the computer may take over |
| `tools/usb.py` | the computer's side of all this |
| `tools/usbtest.py`, `os/boot/usbtest.c` | find out what the controller of a real player does |
| `os/host/usbhw.c`, `usbboard.c` | a model of the controller, and of the chip around it |

## While Nocturne runs

With the cable in, a computer finds a device called "Nocturne", whatever the player is doing, also when it only looks switched off. Its
class is "vendor specific", and it has no endpoints: so no computer looks for a driver or opens a window. The numbers are those of the
original system's drive (`10d6:1101`), which the rule of `nocturne setup` lets the user talk to; class, name and version (`0x0900` for
0.9.0, `0x090c` for 0.9.12) tell the two apart.

Beside the questions that every device has to answer, it knows four requests (`usbdev.h`;
[their numbers](drives.md#for-programs-on-the-computer)). All others are refused.

| Request | What it does |
|---|---|
| read | up to 512 bytes of memory. Never registers: some change when they are read, and where there is nothing the bus could stop |
| press a button | refused as long as the player has not taken the one before |
| show its drives, or no longer | opens [the program for that](drives.md), or closes it |
| go to USB recovery | all eight bytes have to be right, so it does not happen by accident. One bit in them means "without asking" |

- **Somebody may be at the player.** Before it goes, it shows for four seconds that the computer takes over. Back says no, also when the
  buttons are locked, and so does pulling the cable out. A dark screen lights up for that. It is asked where the power menu is, so the
  same things are silent meanwhile: a film rests, and the radio stops; a song and a recording go on. Then the player saves what is being
  recorded and goes, as from its own menu. If it is caught in something, it goes after 30 seconds all the same. A player that only looks
  switched off goes without a question.
- **The sound never waits for the computer.** There are no interrupts: `wdt_feed()` calls `usb_poll()` every few milliseconds, and each
  time one packet moves at most.
- **It never stays silent.** A computer gives the player a number within a second or two. If none has done so four seconds after USB was
  switched on, or after the last one was heard, USB goes off for 0.3 s and on again, then after 8, 16, 32 and 64 s, and every 64 s from
  then on (`nobody()` in `usbdev.c`). At a charger nobody notices that. But a computer that was not ready yet, a controller that has got
  stuck, or a plug that had no contact for a moment need nobody's hand. Before the controller goes off, the player lets go of the line and
  stops its transfers; it stays away long enough for the computer to notice (`usb_off()`). A computer that has given the player a number
  and sleeps is left in peace.
- **The processor's clock stays as it is.** If it changes while the controller is on, the player hangs until the cable is out. The
  controller is on as long as one of its two reset bits is set (`USB_IS_ON`): then `on_crystal()` and `cpu_speed()` do nothing, and
  whoever leaves the system calls `usb_off()` first. With the cable in there is no need to save power, so the processor goes to 144 MHz
  before USB is switched on. For the few songs that need 192 USB goes off, and
  [comes back ten seconds after them](../DEVELOPING.md#the-speed-of-the-processor).
- **It never goes away for nothing.** A player that leaves while a computer is just greeting it costs that computer 22 s: Linux waits five
  seconds for each answer, asks four times, and hears the player only after it has given up and begun afresh. So whoever wants a speed
  that the processor has already changes nothing (`go()` in `speed.c`).
- **It answers before it goes.** Linux asks how many drives there are a second after it has found them. If they go just then, it waits ten
  seconds for the answer and does not see meanwhile that the player is there again: 12 s were measured instead of 1. So `usb_end()` answers
  what is asked until nothing has come for a millisecond, and only then lets go of the line.

It takes 1.5 KB of code and 48 bytes of variables.

## On the computer

`usb.py` knows the player in three modes: `NORMAL` is the original system's drive, `RUNNING` is Nocturne, `RECOVERY` is USB recovery.
`flash.connect()` leads from each of them to USB recovery. If somebody at the player says no, nothing is written, and the command says
why.

Nocturne before 0.9.0 switches USB off. There somebody has to choose **USB recovery** on the player.

For tests on a real player there are [`tools/player.py`](../DEVELOPING.md#on-a-real-player) and `tools/livetest.py`.

## The controller

By its registers it is a Faraday FOTG210, with a DMA channel for each FIFO. There are public descriptions: Linux has a driver for the
older form (`fotg210-udc`), and Bouffalo Lab's SDK for the BL616 names the registers of the newer one (`usb_v2_reg.h`). They leave open
what matters most to a driver.

`tools/usbtest.py` finds that out, and how fast it is. It needs a computer with Linux and the player in USB recovery. A small program goes
into the player's memory and appears as a drive of 8 MB that cannot be written. The script then tries everything that a driver may want to
rely on. Nothing is written to a storage. The player keeps a list of what it saw, which goes into the log
(`~/.local/share/nocturne/player`). After four minutes at most it is back in USB recovery, also if the program crashes or hangs; the
script then loads it again and goes on. `tools/usbtest.py log` fetches the list of a run that was broken off, and `tools/usbtest.py reach`
only looks which memory the controller reads and writes, in half a minute.

`tools/usbtest.py stop` does nothing but break off transfers to the computer, in the middle of a packet at hundreds of places, by the
drive's own reset and by a bus reset, in every way that a driver could use, and says which of them really end a transfer. Then it measures
how long the player is away for the computer when USB has to be switched off and on. That takes about a minute.

### What no description says

- **A DMA channel that is at work cannot be stopped by writing to its register:** its start bit stays on. What is written there is only
  its new length. With the length 0 it goes on as well, moves four bytes as soon as it can, and hangs together with all others until the
  whole block is reset. What ends a transfer: its last byte, or the switch of the whole DMA (`DMA_ON`), at any moment, also in the middle
  of a packet. That ends all of them, and their registers are 0 then, so nobody can tell how far they had come. Afterwards the FIFOs are
  emptied (`stop()` in `usbdisk.c`; 116 of 116 on a real player).
- **A computer may give up on a request while a packet of the answer is on its way into the control pipe's FIFO.** The packet waits for ever
  then, and all channels with it, until the DMA is switched off and on. What has come for another channel meanwhile and lies in its FIFO is
  lost by that: the channel counts it and says that it is over, but in memory is still what was there before. The sign that the computer has
  given up (`0x20` in `0x144`) comes first, its next request up to 12 µs later.
- **What comes from the computer just when it gives up on a request may be something old,** and so may what comes while the DMA is switched
  off and on: the FIFO counts the packet, but has the contents of the one before. On a real player that was one packet in fourteen that came
  at such a moment, and nothing tells which one it is.
- **A request can be read without the DMA:** bit 4 of `0x1c0` opens the port at `0x1d0`, and each look at it takes four bytes. That is the
  only safe way. If the computer gives up while the DMA fetches a request, its channel can stand still for good, until the whole block is
  reset; and if nobody waits for it any longer, it can still bring the eight bytes two milliseconds later, into memory that is something else
  by then (`fetch()` in `usbdev.c`; 124,000 commands and 2,100 requests that were given up on a real player).
- **A packet that the computer is just fetching stays in its FIFO,** however often that is emptied. On a real player it was still there after
  twelve tries in 12 µs. So `stop()` in `usbdisk.c` tries for up to a millisecond before it takes that for a fault.
- **Two FIFOs that are joined are two halves,** each with its own bit that empties it. After a transfer to the computer is stopped both
  have to be emptied. What is left in the second one goes out in front of a later packet, and the computer refuses a packet of 1024 bytes.
- **At a bus reset** the controller forgets its address and empties its FIFOs by itself. A transfer that waited goes on, and fills them
  again.
- **Into the FIFO of the control pipe** nothing can be put unless a request is being answered. Whoever tries it waits for ever.
- **What is put into the FIFO of a halted endpoint is lost** when the computer meets the halt afterwards. The status of a command has to
  wait until the computer has cleared the halt.
- **It cannot write everywhere.** It reads the main memory and `0x158000`, but what it writes to `0x158000` is lost, and its transfer ends
  as if all were well.
- **If the DMA hangs all the same,** USB has to be switched off and on, and the moment matters. During a bus reset the computer has the
  player back after a second. But if a computer with Linux waits for an answer it does so for five seconds, although nobody is there any
  more. Whoever is back earlier is not heard then for up to 44 seconds; whoever stays away for six is found after nine (`away()` in
  `usbdisk.c`).
- **Nobody may touch its registers while it is off.** A trial version that did so left USB once, in the middle of a long read, and only came
  back when the cable was plugged in again; all else went on as ever. That may have been the reason; a test program has read two of them
  then without harm. In `usbdisk.c`, which waits
  for storages while `usbdev.c` may switch USB off, `rd()` and `wr()` see to it, and in `usbdev.c` each function that others call.

The model does the same, and complains about everything that would freeze a real player.

## Tests

| | |
|---|---|
| `host` | `usbdev_test.c`: found as Linux, Windows and macOS do it, at both speeds, with late answers; then nonsense, resets, a cable that is pulled at any moment, a charger, a DMA that hangs |
| `live` | the finished system in an emulator with a computer at its cable: all of `tools/livetest.py`, somebody at the player, a dark screen, a charger, a computer that sleeps, switching off, a player that is caught in something |
| `usb` | in the simulator a computer asks wherever the player may be: in the dark, with locked buttons, in the power menu, beside a song, the radio and a recording; and the cable comes out meanwhile |
| `usbtest` | the program of `tools/usbtest.py` on the model, also where that behaves in the other ways the descriptions allow |
| `flash` | an installation on a player that runs Nocturne; somebody there says no |

- **In the simulator** `pc:in` plugs the cable into a computer, which finds the player and with `ASK=N` reads its state N times a second.
  `pc:next`, `pc:play` and so on press a button from there, `pc:go` asks for USB recovery, `pc:now` does not wait for an answer, and
  `pc:show` asks for the drives.
- **On a real player** `tools/livetest.py` starts the system built here from the memory, so nothing is installed, and leaves the player in
  USB recovery. It tests what the player answers, its memory, a hundred resets, broken-off and unknown requests, buttons, and with `music`
  the sound under a stream of requests. `tools/livetest.py there` tests the system that runs already, and leaves it running.
