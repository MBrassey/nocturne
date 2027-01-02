# Recorder

- **The program:** [Three programs](#three-programs) · [The list in memory](#the-list-in-memory) · [The screens](#the-screens) ·
  [How it is recorded](#how-it-is-recorded) · [Beside a song](#beside-a-song) · [Marks](#marks)
- **The recording:** [From the microphone to the file](#from-the-microphone-to-the-file) · [When the card fails](#when-the-card-fails) ·
  [What else has to wait](#what-else-has-to-wait) · [Into the player's own storage](#into-the-players-own-storage) ·
  [Linking in advance](#linking-in-advance) · [What else is worth knowing](#what-else-is-worth-knowing)
- [Memory](#memory) · [Tests](#tests) · [On a real player](#on-a-real-player)
- What it does: [the manual](../MANUAL.md#record)

## Three programs

| | |
|---|---|
| `memos.c` | the first page and the list, with playing, deleting, and the way to [a new name](files.md#new-names). Music goes on beside it |
| `recsetapp.c` | how it is recorded: MP3 or WAV, where to, and with or without noise |
| `recapp.c`, `recorder.c`, `adc.c` | recording: the screen; from the microphone to the file, and the marks (`recorder.h` lists its errors); the sound input. They have the sound for themselves |
| `mp3enc.c`, `quiet.c` | [the encoder](mp3enc.md) and [the noise filter](quiet.md), read into the decoder's place when they are needed |
| `clipapp.c`, `voice.c` | [a recording in another voice](voice.md), or a part of a song, saved as a new one |
| `chain.h` | links the clusters of a long file in advance |
| `place.h` | on which storage a recording goes, how much room there is, and where it begins in the player's own |

Each takes the place of the one before: `app_alone(APP_MIC)` begins a recording, and `over()` in `recapp.c` leads back with `app_next`.
`app_page` then says `PAGE_SAVED` if there is a new one to be highlighted. An alarm in the middle comes first: it leads to the list as
well, and there presses Play on the disc, so that what it has cut short goes on in a new recording.

The [radio's recordings](radio.md#recording) have `tapes.c`. What is said here about the player's own storage counts for them, too.
[Pulse](pulse.md) writes a minute of what it plays into the same folder, as WAV with 44.1 kHz in stereo and named after the pattern. By
that rate the list knows that it is music, as [a part of a song](voice.md) is, and shows a note. An MP3 in stereo is from the radio, and all
else from the microphone: **Echo** and **Hall** make a memo stereo, too, but it stays at 24 kHz.

## The list in memory

There are eight bytes for each recording: date and time, whether it is a memo, its number, the storage, and its place in the folder.
Names, lengths and marks are read when a row comes into sight. So 1,300 fit, and a file may have any name. `find()` goes straight to the
place (`f_goto()`) and reads the entry there. If another card is in, it refuses.

- **Order:** by date. If the clock was not set, a file has none that means anything (`SET_ONCE`). Then a memo belongs behind the one with
  the number before it, one of the radio behind the one that stands before it in the folder.
- **More than 1,300:** the older half goes whenever the list is full, and from then on nothing older is taken up.
- **What is left out:** folders, hidden files, other kinds of files, and memos without any sound. Those are left when the power goes away
  in the first seconds, and the next recording removes them.
- **Its length** comes from the header and the size of the file, because the header of one that was cut off says "as long as possible". An MP3
  file says in its first frame how many follow (`read_mp3()`). If it does not, or if that cannot be, its size and its bit rate tell.
- `tick()` looks again when something has changed (`store_rev`), when the radio has finished its recording and that has a length, and at
  midnight, when *Today* becomes *Yesterday*.
- **When a memo ends**, its page goes, and the list is back without anybody having asked for it. A button that is let go just then was
  pressed for the page: in the list Back would lead out of the Recorder, and Next open its menu. So none counts for the first half
  second (`alone`).

## The screens

`memos.c` draws one scene from a few numbers (`arrange()`): the middle and the size of the disc, how clearly the words below it are to be
seen, where the first row is, and where the light is. When another row is highlighted, all of them go from the old values to the new ones in
80 or 160 milliseconds (`spot()`, `glide`), so everything moves in one piece. While a card answers slowly the display stands still, and that
must not show anything halfway: the words give way as soon as a row reaches them, and what another button leads to, or what has changed on a
storage, begins when all is in its place. The disc and its microphone are drawn from their size, not from a picture. Whatever the light
touches is drawn a second time in dark, also while it moves. As long as **Play** cannot record (`unlit` says why, `cure` what to do, once
somebody presses it) the disc has a light of no size in its middle; then that grows.

The highlighted row has day and time in a second line, and at its end one sign: what kind of recording it is, or, if it plays, that. If it
has marks, `flag()` draws a flag with their number there instead of the first and beside the second. At least three pixels stay empty
between the day and the flag. Beside a long day ("Yesterday 18:07") that leaves no room for the number, and beside the sign of one that
plays sometimes none for the flag, either.

Beside the disc stand the sign of **Next** and "MP3" or "WAV": that button leads to the page where it is chosen, as long as the disc has the
light. On a recording it asks whether to delete that.

While something is recorded one quiet line below the wave says what it becomes and how long that can go on (`room_left()`). It is only drawn
anew when its number is another one. In the last ten minutes the title says it instead.

The wave in `recapp.c` has a bar for each piece of sound of 64 ms (`rec_level()`). It is drawn anew for each one, 15 times a second: that
takes 7 of the 64 ms, and 10 when all bars are high. With the noise filter, what that takes away stands dark behind each bar: so
everybody sees that it is on, and what it does. **Sound comes before pictures:** `rec_pump()` asks for no picture as long as
something waits to be written, but for two a second, and for none when half of the room for what waits is used up. Without that rule a slow
card lost pieces of the recording, because the wave took the time that it needed. While the display is dark nothing is drawn.

`ui_button()` in `ui.c` draws the signs of the buttons in their rings, for all programs.

## How it is recorded

`set.record` has it (`settings.h`), in four bits of the settings' file. The clock's registers have no room for them. So while that file can't
be written, a choice counts until the player goes off, and the page says so once. Without the file it is MP3 with 96 kbit/s, onto the card, with
all sounds, as on a new player. The quality begins with 3, "nobody has chosen anything yet": then a file that is found later counts
(`settings_load()`). Whatever is changed on the page, the quality is written with it, and counts as chosen.

| | Microphone, 24 kHz, one channel | Radio, 48 kHz, two |
|---|---|---|
| Small | MP3, 48 kbit/s: 22 MB an hour | 128 kbit/s: 58 MB |
| Good | MP3, 96 kbit/s: 43 MB | 192 kbit/s: 86 MB |
| Best | WAV: 173 MB | 224 kbit/s: 101 MB |

The radio has no WAV. With 192 KB a second there would be 0.3 seconds of room for a slow card, and at half the rate it would end at 12 kHz:
that is duller than MP3.

No recording is refused as long as one of the storages takes it. Recorder, radio and Pulse ask `place_dir()` in `place.h`:

- `rec_dir()` in `library.c` gives the folder on the chosen storage if that can be written, else on the other one.
- With less than 16 MB there (`PLACE_SCARCE`) and more on the other one, it is the other one. Below 32 MB a card's own word for how much is
  free is not believed (`mount_volume()`). The Recorder's list counts that while nobody presses anything. For the others it is not known until
  FatFs has looked for room and found none (`create_chain()`).
- If it goes wrong all the same, `place_else()` says where to try next. The Recorder, the radio and Pulse do that at once if nothing is
  recorded yet. A card that is not just full gets the mark `REC_REFUSED`: then the player itself takes recordings until a card is started or
  somebody chooses anew. No file has that mark. The player's own storage closes by itself.

The page and the sign on the disc's page show what will happen, not what was wished, and look again whenever a card comes or goes (`store_rev`).
`place_said()` has the words for one that went elsewhere. `sim/closed_test.py` goes through all of this.

The solid in its middle (`solid.h`) has the more edges the better the quality is, and grows out of a point when that is changed. The dust
that comes along with the sound is the noise: with the filter none of it gets past the solid.

What is chosen there is on the display at once. It is written when no button has been pressed for a second, or when the page is left
(`save()`): a slow card takes half a second for that, and whatever is pressed meanwhile would be lost. No line may lie over another one while
the light is on its way, however short that is: the second line of a row comes when the row below has made room for it.

[The noise filter](quiet.md) is for the microphone only. What the radio has of noise is not the same all the time, and music would lose with
it.

## Beside a song

A song needs the storage all the time, and FatFs goes through a long folder or the table for a long file in one go. While marks are looked
for and while a file is deleted, `disk_watch` is `beside()`, which lets the song read on just before a single sector is read. That is the
only moment when it may; `sim/window.c` stops the simulator at any other. If the radio records, it is left out, because that would write.

If what is to be deleted plays, or anything from the player's own storage does, the sound ends first (`going`): a write there may take two
seconds. Meanwhile the title says **One moment**.

What played before the first recording is kept in `before` and becomes the last song again when the list is closed. `before.cut` says
whether it was playing then, or whether that was the radio. Home asks for it (`go_home()`), not More, where Play would open the Recorder
again.

## Marks

One press of **M** is one mark, however long it lasts. They are lines like `0:12:34 MARK 2` in a file with the same name, but `.MRK`.
`marks_of()` reads it in pieces of 64 bytes, of any length, and skips what it does not understand. In Now playing, the shell offers Next and
Previous to the list first, as `KEY_FWD` and `KEY_RWD`, and reads its code again for that; if `leap()` returns 0, they mean what they always
do. It does so for anything that does not play from one of the two folders `REC`.

The marks go with their recording wherever the player copies, moves or deletes it, or gives it a new name: in the list, in the song's menu,
and in [Files](files.md#never-half-a-file). Only a computer may leave such a file behind. It does no harm: its number counts as used
(`next_num()`), so no new memo gets the marks of another.

A recording that is the last song when the player starts goes on from Home with its list below it (`song_again()` in `shell/playing.c`): `open()`
finds it there because of `play_one`. So it has its marks, its place among the others, and Back leads to the list.

## From the microphone to the file

The input gives one sample in the upper half of each 32-bit word, 24,000 in a second. The DMA (channel 5) fills one buffer of 64 ms while
the other one waits its turn. `take()`, called by every `wdt_feed()` (`feed_also`), packs what is full to 16 bits and puts it into a
queue. `rec_pump()` writes the queue, 6 KB at a time or more, as a card likes few and large writes.

For MP3 the samples go into a small ring first (`ring`), and `take()` gives them to the encoder, 576 at a time: once for each call, or more
often if the next buffer would have no room else. What it makes goes into the same queue, which then has units of 1 KB and not of 3.

With the noise filter `listened()` sends the samples through it first, in the buffer in which they came, a sixth of them for each call of
`take()`. The buffer has to be free again before the other one is full, 64 ms later. So if nobody has asked for 8 ms, or 20 have passed, all
the rest is done at once: in the simulator it is free after 31 ms at most, also when all that is drawn is slow. The last hundredth of a
second stays in the filter when a recording ends.

- **A slow card** may take half a second for a write. The queue has room for 1.28 seconds of WAV, or 3.9 of MP3 with 96 kbit/s (with the
  noise filter 1.41 and 3.6). It lies in memory that only a song needs: the decoder's data, what is read ahead, the sound buffers. So that
  buttons are answered soon, no write is to last more than a quarter of a second: `portion()` in `portion.h` says how many parts that are.
  And `rec_pump()` does one thing at a time: it writes, or it makes safe what is written (`save()`), with the marks.
  But a card that needs as long for a short write as for a long one gets long ones, or it would fall behind.
- **A card that is too slow**, with more than about 10 ms for each sector, or 40 for MP3, does not get everything. Then `rec_missing()` is
  1, the page says "Slow card: parts lost" at once, and "Saved, parts missing" comes at the end. What is there are whole parts in their
  order.
- **The file** is [MP3](mp3enc.md#a-file-of-the-player), or WAV with 16 bits, one channel, 48,000 bytes a second. Its header has 16 KB, most
  of it in a `JUNK` chunk or an ID3 tag, so everything is written in whole sectors and pages. It says "as long as possible" until the end is
  known. `f_sync()` saves the length in the folder, after 5 seconds at first and later every 44, so a loss of power costs the last 44
  seconds at most. `wav.c` plays such a file up to its end, and also those of older versions, with headers of 4 KB or 44 bytes. In an MP3
  file the length that is saved ends with a whole frame (`CHAIN_WHOLE`), so what a loss of power leaves can be played without a complaint.
- **Its end** comes by the user, a full card, an error, or just below 4 GB, after nearly a day. In every case `finalize()` first saves the
  length and then writes the true sizes at the beginning, which so never tells of more than there is, whenever the power goes.
  `rec_finalized()` says whether all that worked, and only then the screen says "Saved".
- **The last ten minutes** stand in the title, and in a pause, where that says "Paused", below the wave. They are counted from the room
  there was at the beginning (`ends`), as the storage itself no longer tells: what is linked ahead in its table counts as taken. And they
  are counted by the bytes that are written, not by the time: in the player a pause as MP3 takes up to 16 KB, as much as 2.7 seconds of
  the smallest kind, but lasts 0.8 at most. If a card does not know its room, nothing is said.
- **A pause** closes the input. If it cannot be opened again, the page says so and stays paused, and Play tries once more.
- **Names:** `MEMO0001.MP3` in `/REC`, one higher than the highest there is of any kind, for the radio `WAVE 88.MP3`, then `WAVE 88
  (2).MP3`, and only a new file is created (`FA_CREATE_NEW`). So nothing is ever written over, and a number is never given twice, even if
  one recording is on the card and the other in the player.

## When the card fails

A bad contact can spoil a single transfer. FatFs then takes the card for a new one: files that are open count as lost, although nothing
has happened to them. It does so even without an error, if what failed was its note of how much is free. So `recorder.c` asks `recovers()`
before it writes marks and before it closes the file: if it is still the same card, that goes on. `save()` keeps a copy of FatFs'
variables for the same reason. FatFs has taken clusters for a piece before it writes it. So `put()` calls `f_again()` (`fs.c`), and the
second try gets the same ones, or they would belong to nothing afterwards.

If it fails for good, `ended()` in `recapp.c` says what is true whatever the card does then: what the last `f_sync()` has made safe can be
played, once the card is back in (`rec_kept_secs()`: *Saved up to 0:11*). What the display had counted beyond that is lost, and its seconds
are named, too. After a pause nothing is. That it *is saved* is only said if `finalize()` has worked.

During a pause nothing is written, so nothing would fail. `recapp.c` looks every half second whether the card is still there
(`sd_here()`), and ends the recording if it is not.

The list tries twice as well, and reads it all once more if something was missing. A row that cannot be read stays empty, and nothing else
is played or deleted in its place: `erase()` compares the name with the one the question was about.

## What else has to wait

Music and the radio stop first, as the recorder needs their memory. While it is open, the sleep timer stands still, and while something is
recorded, the player does not switch itself off for being left alone. The power menu and an [alarm](clock.md#ringing) save the recording
before anything else. An empty battery gives no notice, so then the last 44 seconds may be missing.

## Into the player's own storage

Without a card that can be written, recorder and radio record there. If that storage takes nothing more either, they ask for a card.

The flash there has pages of 16 KB in blocks of 8 MB. What is written goes to a log of its block first (`nand.c`). If that was written in
order, from the first page of the block to the last, it becomes the block, and nothing is copied. Any other log takes two pages for each
write and ends with a copy of the block, after about 250 writes. A copy takes one to two seconds. The memory of the recorder bridges 1.28
seconds of WAV and 2.4 of MP3 with 96 kbit/s, that of the radio 0.5. So during a recording there must not be a copy at all.

| | What is done |
|---|---|
| The recording itself | begins with a block (`place_find()`), and goes there in whole pages. They are put together in memory that only a song needs, which is lent to the storage (`nand_lend()`). The header fills the first page |
| The table of the file system | FatFs links the clusters of a file one by one: six small writes for every 8 MB. `chain.h` links them in advance, in one go |
| The length in the folder | is one small write. It is done only when a page has just been completed (`nand_room()` is 0), and less and less often: see below |
| Other files | go past the page that waits, in pieces of 1 KB (`page_waits` in `diskio.c`). The settings and the list of stations are not written while that could mean a copy (`nand_due()`, `save_later()`) |
| Logs from before | are ended first (`nand_tidy(1)`): the recorder's first page does it step by step while the disc is highlighted and nothing plays. If a recording begins before that is done, only what is due comes first, before the microphone is on (`recapp_open()`): a copy later on would cost the first words. The radio ends what is due, else goes on for four seconds at most, as the listener waits |

On a card nothing of this is needed, and `chain_write()` is `f_write()`.

If the power goes away all of a sudden, this much is missing at the end:

| At most | Recorder | Radio |
|---|---|---|
| on a card | 5 seconds of the first ones, later 44 | 6 seconds |
| in the player, in the first ten minutes | 5 to 44 seconds | 6 to 48 seconds |
| in the player, later | a fourteenth: 4 minutes of an hour | the same |
| the same with a nearly empty battery | 44 seconds | 44 seconds |

8 MB there are never used for recordings: the settings need them.

## Linking in advance

When a page has been completed and the recording is less than 100 clusters from the last that is linked, `chain_change()` reads 16 KB of
the table into the lent memory (which is free at that moment), links what is free behind the end, and writes it back. It takes as much
again as the recording has by now and 16 MB more, up to 128 MB; so little is lost by a cut. At the end `chain_end()` gives back the rest.

- **The power may go away at any page.** The new clusters are linked first, and the one that leads to them comes last; when they are given
  back it is the other way round. So a cut can lose some free space, but no file ever leads to a free cluster or into another file. After
  a cut the file may have more clusters than its length needs. That is allowed, and deleting it frees them all.
- A FAT32 drive notes how many clusters are free. FatFs would not write that again while a recording goes on, and after a cut the number
  would stay too large by all that was linked. So the first linking notes that it is not known, and `chain_end()` writes the right one.
  FatFs writes there only if its `fsi_flag` is 1; the 2 that is added to it meanwhile keeps the note, even if other files are written.
  After a cut the player counts again, with the next recording, copy or look into Files.
- If the next cluster is taken, or on exFAT and FAT16, FatFs goes on alone. That is right too, only copies are possible then.
- Clusters have to be larger than 1 KB, or there would be a copy after each `f_sync()`, and a second would be missing. A drive of this
  size has 32 KB; only small images for tests have less.
- Other files look for their clusters elsewhere (`last_clst` is put back after each write), and eight clusters before the recording are
  left to them.
- A piece of 1 KB that does not continue the page goes past it (`nand.h`). FatFs makes such pieces when a cluster ends 1 KB behind the
  beginning of a page. Right after the memory was lent anew that would cost a copy, so that moment is not taken. And if a file goes on
  elsewhere with such a piece, nothing would ever complete the page that waits: `chain_write()` writes it out.

In the model of `chain_test.c` one recording of 4 GB on 60 GB needs 13 copies without `chain.h`, and none with it, with 430 small writes
in all. In the simulator, on 8 GB, the first copy came after 27 minutes of radio and 47 of the recorder; now there is none in 5 hours.

## What else is worth knowing

- **Buttons:** a step of `nand_tidy()` takes up to two seconds, a card may take half a second for a write, and a slow one a second for the
  rest when a recording pauses or ends. `keys_poll()` would not see a short press in this time. So `wdt_feed()` looks at the buttons meanwhile
  (`glance.h`), and the press comes afterwards: whoever presses Play twice has a short pause, and does not speak into one that goes on. Only the
  page that says what went wrong takes no answer in its first 0.7 seconds, or a press from before would close it unread.
- **Pause:** the page is completed with silence, a sixth of a second at most, and made safe. In MP3 that is up to 0.8 seconds, and on a card
  a few hundredths for the last kilobyte.
- **Errors.** After a failed write FatFs' own variables cannot be trusted, so the recorder keeps a copy of them (`was`) and tries a second
  time, once the card has been started again. The player's own storage closes itself after an error, and only a new start opens it again.
  The message says so, and if nobody does it, the player starts anew by itself once it lies in the dark with nothing open (`store_tick()`).
- **The stack** has 24,576 bytes. When a page is written the storage needs 16,448 of them, and from `pump()` in `tapes.c` on it is up to
  17,900 with the file system. That is called from `player_fill()`, so also while a program draws. It does nothing if a program is more
  than 5,000 bytes deep (`DEEP` in `tapes.c`), and the next call has to do it: **a program must not stay that deep for longer than a third
  of a second.** Today the deepest is at 2,640. The recorder needs 18,400 in all.
- `chain_begin()` and `chain_end()` belong together, also when a recording could not begin; then `nand_lend(0)`.

## Memory

| | Code, of 10,752 bytes | Variables, of 14,000 bytes |
|---|---|---|
| List | 10,724 | 12,416, of which 10,400 are the 1,300 recordings. More than 12,560 [cannot stay](../DEVELOPING.md#parts-read-when-needed) while one of them plays |
| Recording, with `chain.h` and the microphone | 10,360 | 12,896 |
| How it is recorded | 4,352 | 272 |

What runs only once when a recording begins is a part of its own (`rec_once`, 2,044 bytes), read into the strip that pictures are drawn in.
The encoder has 13,260 bytes in the decoder's place, and 9,812 of the variables' place for itself. The noise filter has 2,144 in the place
of the radio's code, and 6,916 in `codec_more`.

Always in memory, for recordings without a card: about 400 bytes of code, 300 of them so that Memos shows both storages, the rest in
`diskio.c` and the shell. About 240 more there for what Home and the song's menu know about recordings and the radio. The signs of the
buttons take 420; they are there for all programs. The radio has
[its own](radio.md#memory-and-time). Of the stack no function here needs more than 200 bytes in the list, and 408 when a recording begins.

## Tests

| | |
|---|---|
| `encoder` | [the encoder](mp3enc.md#tests) by itself |
| `memos` | the first page and the list, on both storages, and the page that says how it is recorded: order, days, room, odd names and damaged files, 5,000 recordings; playing, marks, the song before; deleting on FAT16, FAT32 and exFAT with clusters of 512 bytes to 32 KB, also beside a song from the same card. Every other file is compared afterwards, and the file system checked. The power goes away at every single write of a deletion; single transfers fail; cards are pulled out and exchanged; alarms, headphones, any button at any time |
| `memo` | the microphone hears a number that rises with each sample, so every missing one shows, and in MP3 a sound that is different at any moment: card and own storage, slow ones, slow drawing, pauses, marks, the power menu, all that ends a recording, and whether the page then says what is in the file; and one single transfer fails, a different one each time. Somebody has to look at the microphone at least every 20 ms (`looks:20`). Short presses during the storage's work are not lost (`playflag:120@900`: Play, for 120 ms, 900 ms from now) |
| `memotest` | [the tool below](#a-memo-of-two-minutes) with the finished system in an emulator, on a card and in the player, as MP3 and as WAV. It has to find a hole, to press nothing where nothing can be recorded, and to leave all other recordings as they are |
| `host` | `chain_test.c`: `chain.h`, `place.h`, `diskio.c` and FatFs on a model of the storage with its logs. 200 file systems of all kinds, more or less full and in pieces, while other files change; in every second one the power goes away at some page. Then recordings of 4 GB and 1 GB for the places clusters can have within a page. `chain_test 200 5000` does more, `ALL=1` takes every place |
| `tape`, `stations` | the same for the radio; random buttons with both storages, and whatever was recorded meanwhile has to be a recording |
| `cut` | the power is lost after every single sector that is written, by the microphone and by the radio; no file tells of more sound than it has |
| `clock`, `clockown` | an alarm or a timer interrupts a recording: it is saved, and the next one begins afterwards. Both are whole |

Steps and variables of the simulator for this: `BUILTIN=image` is the player's own storage, `BUILTIN_WRITE=0` lets it be written, `=N` lets
it close at the Nth write, and without that variable it can only be read; `NANDWRITE=` µs for a page, `NANDCOPY=` for a copy, `NANDDUE=N`,
or later `due:N`, parts to be put in order; `deaf` lets the microphone deliver nothing any more, and after `nomic:1` it cannot be opened;
`copies:N` stops if there were more copies during a recording, `shut` closes the storage. `QUALITY=N` is what the settings begin with
(`REC_GOOD` and so on in `settings.h`), and `HEARD=file` keeps what the encoder got and made, and what the noise filter got.

What is drawn in parts is compared with the whole screen drawn at once (`REDRAW=1`), also while it records. That is done about eight
times a second, and only what was wrong 15 times in a row counts. So a check has to wait for 2.2 seconds after what it wants to see.

## On a real player

Two memos were recorded on one with version 0.9.81, as MP3 with 96 kbit/s and onto a card: two minutes with a pause, three marks and a dark
display, and 81 seconds. Both were played, the first from mark to mark, copied, compared and deleted again. What was measured:

| | |
|---|---|
| Is anything missing? | no: 1,105 pieces of sound in a row, 74 seconds, each came within 3 ms of its time by the player's own clock. After one that is lost all others would be 64 ms late |
| How long the card takes for a write | mostly 15 ms, one time in a hundred 64 to 71, at most 79 |
| How much sound waited at a time | at most 0.5 s. There is room for 3.9 |
| What the player noticed itself | no gap, no stall, no error of the card; 7,468 bytes of its stack were never used |

So far only in the simulator, and in an emulator with the program that is built for the player: WAV, the noise filter, hours at a stretch, and recordings that go
into the player's own storage.

### A memo of two minutes

`python3 tools/memotest.py` records one, with a pause, three marks and a dark display, plays it, copies it to the computer, compares, and
deletes it from the player again. That takes about four minutes, and nobody has to be at the player. It has to be on, with the system
built here installed, at a computer with Linux and numpy.

- The tool opens nothing but More and the Recorder, and the volume is down to nothing meanwhile. Afterwards it is what it was, and the
  player is at Home.
- It deletes only what it has recorded: it reads whose name is in the question before it answers, and compares the names, lengths and
  times of all other recordings afterwards. If two recordings have that number, it deletes neither, wherever they are: it looks at both
  drives, and right before it deletes at the player's own list, too.
- It records as it is set, and changes no setting. The noise filter takes most of the test's noise away, too; what is left is enough to find
  a hole.
- The copy stays on the computer until the next test: `memotest.MP3` or `.WAV`, and `memotest.MRK`, in `~/.local/share/nocturne/player`.
- It needs a card, or the player's own storage if that can be written: without either it says so, and presses nothing.

The same by hand. The seconds are those on the display, which stand still during the pause:

| At | Button | |
|---|---|---|
| | **More**, **Recorder**, **Play** | it records |
| 0:20 | **VOL**, **M** | the first mark |
| 1:00 | **VOL**, **M** | the second |
| 1:10 | **Play**, and ten seconds later once more | the pause |
| 1:35 | **VOL**, **M** | the third |
| 2:00 | **VOL**, **Back** | the end |

**VOL** does nothing while it records. But the first button in the dark only lights the display, so it comes first.

What has to be right then:

| | |
|---|---|
| The list | the new memo is highlighted: its number, 2:00, and a flag with a 3 |
| Playing | **Play**, then **Next** three times: 0:20, 1:00, 1:35 |
| The length | `REC/MEMO0001.MP3`, or whatever its number is, has 16,384 bytes, and 12,000 for each second with **Good**: about 1,456,000 if it is 2:00 long. `ffprobe` says how long it is.<br>`MEMO0001.WAV` has 48,000 for each second: 5,776,384. What follows the first 16,384 is a multiple of 3,072, a piece of 64 ms |
| The marks | `REC/MEMO0001.MRK` has three lines: `0:00:20 MARK 1`, `0:01:00 MARK 2`, `0:01:35 MARK 3` |
| No hole | The ear misses a lost piece, and the length hardly shows it. `memotest.py` counts the pieces while they come from the microphone: after a lost one all others are 64 ms late. For a memo recorded by hand there is a noise that is different at any moment: `memotest.py sound noise.wav` makes it, a loudspeaker beside the player plays it, and `memotest.py check MEMO0001.MP3` says where how many milliseconds are missing |

The tool prints `ok` or `BAD` for each of these, except what the list says. If the noise plays beside the player, it looks for holes in
that as well. And it tells what cannot be seen from outside:

- how long the storage takes for a write, 6 KB of WAV or up to 8 of MP3: mostly, one time in a hundred, and at most; and how much of the sound
  waited at a time. When half of the room is used up the wave stands still;
- whether the player has noticed gaps in the sound, stalls or errors of the card meanwhile;
- how much of its stack has never been used.

### By hand

1. Open the list with some hundred recordings on a card, while a song plays: how long until it is there, and does the song go on?
2. Go up and down with the button held. The light must not lag behind.
3. Delete a recording of an hour while a FLAC file plays from the same card. There must be no gap.
4. Speak softly, normally and closely into the microphone. How high does the wave go, and is the sound clean where its ends were not red?
   Does it move smoothly?
5. Without a card, open the Recorder and press **Play** while it says **Getting ready**. It has to begin as soon as it can.
6. Record onto a slow card, and press **M** and **Play** again and again: none of them may be lost.
7. Pull the card out while it records, during a pause, and while the list is open; put it in again.

To be seen once its own storage is written:

1. How long a page and a copy take. `nand_tidy()` has to stay below two seconds, or **Getting ready** takes longer than it says.
2. A memo of two minutes with a pause, one of two hours, and an hour of the radio while its list and the volume are changed: play them to
   the end, and compare the lengths with a clock.
3. Microphone and radio on DMA channel 5 while the storage writes on channel 3.
4. Holding **Play** for ten seconds in the middle of a recording. It has to be there up to the times in the table above, and the computer
   has to find the storage in order. (`fsck.fat -n` may speak of a chain longer than its file, of clusters that belong to nobody, and of a
   wrong number of free ones; never of a cluster in two files.)
5. Switching off while it records.
6. "stack never used" in `tools/player.py report` afterwards: not below 3,000.
