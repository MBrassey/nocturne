# Bluetooth

- [The module](#the-module) · [Messages](#messages) · [Connections](#connections) · [Volume](#volume) · [Tests](#tests)

| | |
|---|---|
| `bt.c` | the driver: messages, devices, connections |
| `bt_hw.c` | the serial port, its DMA, and the module's power |
| `shell/phones.c` | the page for them, and `bt_tick()`: what a connection means for the song, the radio and the screens |

## The module

A chip of its own, an Actions ATS2851, does everything that has to do with Bluetooth: radio, pairing, codec. Its sound input hangs on
the player's own sound output, so the converter always has to run, and nothing in the player knows the codec in use.

Commands go over a serial port, UART0 with 115,200 baud. The receive DMA fills a ring for as long as the module is on. It moves 8
bytes at a time, so the end of a message stays in the port and is read from there by hand. GPIO 20 is the module's power. When it goes
off, its data pins have to be low, or they would feed it.

## Messages

`AA`, length (2 bytes, the upper one first), code, contents, checksum: all bytes after `AA` add up to 0. The length counts the code and
the contents. The module acknowledges each command with code 0, and the next one is sent after that. Without an answer for 0.4 seconds
a command is sent again, three times in all.

| Command | |
|---|---|
| `00`, `01` | search for devices, stop that |
| `03`, `04`, `29` | connect, disconnect, call off a try |
| `06` | version, and with a 2 the start of the module |
| `24` | off |
| `25`, `26` | ask for the volume, set it |
| `2A`, `2B` | paired devices, forget one |
| `30` | mode |

| Answer | |
|---|---|
| `00` | acknowledges a command |
| `01` | a button was pressed on the headphones |
| `02` | a connection came, went or failed; for the sound and for the buttons each |
| `03`, `04` | a device was found, the search has ended |
| `05` | a name |
| `06`, `23` | the module is ready |
| `25`, `26` | the volume, a change of it |
| `29`, `2A` | a try was called off; a paired device |

The second byte of a message about a connection means nothing to the original system either. `bt_log` keeps it (kind 3), as it may tell
why a connection ended. That log has the last 48 messages of both directions; `bt_stat` counts bytes, messages and errors:
`tools/player.py peek bt_stat 8`.

## Connections

- **Search:** computers and phones are left out, by the class of the device. There is room for 10 devices. When it is full, one that is
  not paired makes room for a paired one.
- **A module that says nothing** is switched off and on again, three times at most, but never while a song is heard. A module that
  starts afresh by itself is set up again.
- **Lost headphones:** `BT_TRIES` (12) tries, with longer and longer pauses between them, about ten minutes in all. The song waits
  meanwhile and goes on when they are back. It does not go to the loudspeaker unless somebody chooses that ([sound](sound.md)).
- **No messages to keep a connection alive.** The original system sends none either.
- **After switching on** `bt_await()` looks for the headphones that were in use when the player was switched off: connected, or being
  looked for. `set.bt_auto` says so, and `bt_events()` keeps it up to date. Only what somebody does clears it, not a lost connection or
  the end of the search. The player knows the last device by 12 bits made of its address (`bt_sum()`). All of that fits into the registers
  where settings are kept ([storage](storage.md#settings)).
- **While headphones are missing** nothing plays from the loudspeaker unasked: `ask_where()` in `shell/phones.c` stands in front of everything
  that would. `bt_away` tells why they are missing: `BTA_LAST` since the start, `BTA_LOST` they were lost, `BTA_MOVED` the sound was moved
  on purpose. After a start nothing is said about them, as nothing has been lost yet. If the module knows nobody, the search ends at once,
  and the next Play still asks.

## Volume

Headphones that report a volume have one of their own (`bt_abs`). The converter then stays at one level, and the player shows and
sets theirs. Those that report nothing get their volume from the converter. What happens above the limit is described with the
[volume limit](sound.md#volume-limit).

## Tests

`bt` (in the simulator) and `os/host/bt_test.c` (in `host`) have a module that answers late, twice, not at all, starts afresh, loses and
invents messages. Every way a connection can come and go is tried with music, radio and nothing playing, and random buttons with it.
