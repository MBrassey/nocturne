# Changelog

## 0.9.0

New in More
- Find music: all songs by artist, album, genre and title, and a search with two or three letters. It finds new songs by itself. Music ends
  with a row that leads there, too
- Books: opens text files of any size where you stopped, with a title page, chapters, bookmarks, three sizes of letters, six looks, and
  pages that turn by themselves. Music plays on
- Photos: JPEG, BMP and GIF, also moving ones, with a slideshow; turn them, enlarge them. A folder shows its photos beside each other, up to
  nine at a time. The next one is there at once, and the colors of a photo light the dark around it
- Videos: AVI and AMV, upright or across the screen. They fill it, or show the whole picture, and go on where you stopped. A short list
  shows a small picture of the chosen one, its length, and from where it goes on
- Files: copy, move and delete what is on a card, copy to it from the player's own storage, check a card or format one
- Steps: counts your steps all day, on players with a motion sensor: day, week, month, a goal, and walks of their own with distance and
  time. For now the days are only kept with a card

Copying from a computer
- The player is a drive for the computer now: connect it, choose Copy files, and copy. The original system is not needed for that any
  more. For now files can be copied onto a card and from the player's own storage, but not into it
- If the player could not save all that came, it says so, and which files to copy again. An alarm or the timer rings while files are
  copied, too: any button ends it, and the copying goes on
- `nocturne add` and the names of files or folders: one command puts songs, photos, videos, books and playlists into the right places. It
  converts what the player cannot use: MP4, MKV, MOV; HEIC, PNG, WebP, raw files; Opus, Apple Lossless; EPUB, PDF, Word, and many more.
  Each file is compared. Broken off, it goes on where it was

Looks
- Folders have the cover of their album: a picture that lies in the folder (JPEG, PNG or BMP), or the one inside its songs. A folder alone
  is shown large, two have their whole names beside the cover. The menu of a song shows the song's own cover, and so does a list of up to
  three songs
- Nothing stands in a box any more: larger signs and the words lie on the wallpaper itself, and what you are at lies in light. Home fills
  the whole screen, and shows how far the song is, or where on the band the station
- Nine themes, all dark, each with one bright color: Teal, the new default, Blue, Purple, Pink, Red, Orange, Yellow, Green and Grey. The
  wallpaper, the startup picture and what the player shows during an installation have it, too. The screen shows each while you go through
  the list. They replace the seven of before: after an upgrade the violet one is Teal, and all others are the color nearest to them
- Names that are too long rest for two seconds before they move, so they can be read. What all names of a list begin with, like the
  artist, is left out of its rows
- While a song plays, its number stands above it for a moment, then who plays. Once after the player was switched on, it also says which
  button opens the menu
- A list with nothing in it says which files the player can open there
- Settings has five tiles: what happens when headphones are pulled out is with the sound now, and Bluetooth is on Home. The lists say
  below what each row does, and the Bluetooth page what to do next
- A button is shown by the sign that is printed on it, in a ring, with a word for what it does now
- The battery: the emptier, the redder; a lightning while it charges, a check mark when it is full

Music
- After the last song of a folder the next folder follows, unless Repeat is on
- A song from Find music, Files or the Recorder looks as one from Music does, with its wallpaper and cover, and Back leads to the row where
  it was
- Favorites: the menu of a song puts it in or takes it out. For now this needs a card
- Playlists from a computer: M3U, M3U8 and PLS files, also with the folders of that computer in them
- Lyrics from a file beside the song (`.lrc`) take the place of the title
- The menu of a song can delete it. For now only if it is on a card
- Plays Ogg Vorbis
- Plays Monkey's Audio (APE), bit for bit, from Fast to Extra High
- Plays MP2 and MP1, the older relatives of MP3
- A song plays although its name says it is of another kind
- Damaged MP3 songs no longer click or make a loud noise where something is missing
- No more clicks: pausing, going on, winding and skipping fade the sound out and in, within a few thousandths of a second
- Winding during a pause shows where it leads
- The quietest moments of MP3 songs, of FLAC songs above 16 bits and of WAV files with floating point are a little cleaner: numbers are
  rounded once, to the nearest one
- On a slow card a song goes on without gaps now while the settings, a favorite or a long list are saved, and while an alarm rings
- The folders that phones and cameras make on a card are not shown under Music any more, nor videos that lie outside of the folder Music

Buttons and headphones
- Play, held for a second, leads to what plays, from everywhere. If nothing plays, the last song goes on. Back returns to where you were
- Next raises a value in the settings, Previous lowers it. On players without buttons for the volume M opens the menu of a song that rests
- If headphones are pulled out in the moment before a song begins, it waits, silent, and does not come out of the loudspeaker
- Bluetooth headphones that were in use are looked for when the player is switched on again, so BT at start is gone from Settings. Until
  they are there, nothing sounds from the loudspeaker unasked

Recorder, radio, alarm
- The Recorder opens with all recordings, the newest first: listen to them, delete them, see how much room is left. While it records, a
  wave shows the last three seconds, and in the last ten minutes that there is room for, the title counts them. Marks can be reached with
  Next and Previous
- Whatever would end a recording of the radio asks first
- A search for stations that is broken off returns to the station before; it could end in noise. The last station is always kept
- The radio says why nothing comes in, how well a station without a name arrives, and which button does what. While it records, every page
  has a red dot at the top
- An alarm in headphones stays below the limit for the volume
- An alarm that was switched off no longer rings again when the player is started within two minutes

Everything else
- The upgrades after this one need nobody at the player: `nocturne install` finds it while Nocturne runs, and takes over. The player
  shows that for four seconds, and Back says no. For this one, choose USB recovery on the player once more
- The installer also takes a player that came with another version of the original system, if it is the same inside, and puts that
  version back if you remove Nocturne. A player that is different inside is left alone, and described in a file that you can send
- If the cable comes off during an installation, connect the player again and run the same command once more: it goes on
- `nocturne check` says whether a player can take Nocturne, and changes nothing
- `nocturne status` says which version runs on the player
- `nocturne start`, which runs Nocturne without installing it, is for developers: started that way it has no built-in storage and no
  programs, and plays only WAV files
- An upgrade keeps your settings, also on a player without a card
- Before anything is lost there is one question, the same everywhere, and its first answer always changes nothing. The other one needs VOL
  and then Play, so no button that is pressed in a pocket can give it. Forgetting headphones asks now, too
- Your own theme, wallpaper and startup picture also work without a card, from the player's own storage
- Pictures reach the screen four times as fast, and the player's own storage is read three times as fast. The processor slows down while
  it waits, and the screen sleeps while its light is off
- Reset settings also brings the volume back at once
- The player really goes off if the cable goes in just then. It could stay on with a dark screen until its battery was empty
- One failed read at the start no longer leads into the original system: the player tries three times. If a part of the system cannot be
  read at all, it comes from its second copy, which every player has
- Damaged songs, covers, books, photos and videos do not hold the player up any more, and files of more than 4 GB play as far as they can
- If a card has a bad contact while files are copied, moved or deleted, the player puts it in order and says what is not there
- There is a manual now, and a page with all that is known about the hardware
- GitHub tests every change. Anybody can build a release again and gets the same file, bit by bit

## 0.7.0

Looks
- More and Settings are tiles like Home, and Settings has six short groups instead of one long list
- The highlight glides from place to place; new icons, and better contrast in all seven themes
- Names of songs, folders and devices are shown in the letters they are written in: Cyrillic, Greek, Chinese, Japanese, Korean, Thai,
  Hebrew, Arabic and others, with all Latin accents

FM radio, with wired headphones as its antenna
- Finds stations by itself, shows their names and what they say about their program, and keeps a list with favorites
- Goes on while you do other things, and records onto the card
- Areas for Europe, America and Japan; a page that shows how good the reception is

Clock
- Time, date and tonight's moon, stopwatch with laps, timer, calendar, and an alarm that switches the player on
- The installer sets the time

Music
- Plays WMA (versions 1 and 2)
- An equalizer with five bands, ten sounds and one of your own; you hear each change at once. A limit for the volume
- Music plays on while a program is open
- Reads a microSD card with its full clock, about ten times faster than before

Everything else
- Lock buttons, in the power menu (hold Back): nothing happens in a pocket
- The original system stays whole: nothing that can be used in it is shortened any more

## 0.6.1

- Switched off with the cable out, the player starts again when Play is held for about three seconds. Before, only holding it for half a
  minute helped: the chip had lost the setting that says what may wake it, as that was written too quickly after another one
- If it ever does not go off, it stays dark and the next press of Play starts it
- Settings kept without a card are safe while the player is off
- Music no longer shows folders without music, such as the empty playlists of the original system
- The report for a computer says what switched the player on

## 0.6.0

Music
- Plays FLAC, AAC, M4A and every kind of uncompressed WAV, besides MP3
- Music shows the folders of the card and of the player's own storage together; a small sign marks those on the card
- An equalizer: Bass, Rock, Voice, Clear and Soft, in Settings and in a song's menu (M). It never makes a song louder than it was
- Settings > Copy songs says step by step how songs get onto the player, and opens the original system for that
- The sound has a longer breath: slow cards, saving and drawing no longer cause gaps, whatever the kind of song
- A song goes on where it was when reading a card fails now and then, also while folders are opened. Damaged songs lose only what is
  damaged
- The last moment of an MP3 file with tags behind it is no longer cut off, nor is a large cover there counted as part of the song
- Song and artist are found in every kind of MP3 tag: those of old iTunes versions, behind a large cover, and in every encoding
- Winding in the sound of a long film no longer takes seconds for each step
- Cards with the newer kind of partition table (GPT), as computers make them, can be read
- A card that was changed on a computer while it was out is read afresh, and one that is exchanged while something is saved
  can no longer be damaged

Recorder
- A slow card no longer leaves holes in a memo: there is room for 0.8 seconds while it is busy
- Listens right from the press of the button, so the first word is not cut off
- Says when a card cannot be written, instead of calling it full
- The screen goes dark during a recording too, which saves the battery; the first button only lights it up again

FM radio
- With wired headphones as its antenna, also when the sound goes to Bluetooth headphones or the speaker
- Finds stations by itself, shows their name and text, and remembers the last one

Without a memory card
- The settings, the last Bluetooth headphones and the place in a song are kept by the player itself

Bluetooth and speaker
- Keeps trying to get lost headphones back for ten minutes, instead of giving up early
- However badly a connection ends, the next try to connect works; nobody has to switch Bluetooth off and on
- When other headphones take over by themselves, their name is shown even if the first messages about it are lost
- Pressing a button no longer interrupts the speaker, and headphones that are pulled out silence it at once
- The speaker's amplifier rests while a song or the radio is paused, which saves the battery and keeps it silent
- A button with worn contacts no longer counts twice, or as another one

Switching off and USB recovery
- Switching off without a cable switches everything off. Versions 0.5.2 to 0.5.4 only darkened the screen, which emptied the battery
- An alarm set in the original system, or a button that is still held down, cannot start the player again at once
- Left alone, the player switches itself off after half an hour without a button, a sound or a cable, and keeps the place in
  the song. Settings > Auto off changes that to 10 or 60 minutes, or never
- When the sleep timer switches the player off, a dark screen stays dark
- USB recovery shows a picture instead of a dark screen. If the cable is pulled out or no computer answers, Nocturne starts again

Installer
- Can no longer freeze when the player's storage does not answer: it stops that after 12 seconds and tries again by itself
- Restarting the player on the way is certain now, and takes one second instead of seven. Before, the player could stay dark until
  Play was held for 30 seconds
- The screen stays dark less often, and a connection that breaks off is taken up again
- Never reports success before every byte was compared

The player's sounds are new: a small synthesizer plays them. They never hold up anything else.

## 0.5.4

- The built-in storage is there on the first start after an installation too: the player finishes the installation, then restarts once by itself
- Two more sounds of its own: a short one on the way to USB recovery, and another when an installation is complete. Settings > Sounds switches them all off
- Faster timekeeping, and some room in the memory

## 0.5.3

- Notices by itself when a memory card goes in or out, and uses the built-in storage without one, also while a song is paused
- A card that cannot be read no longer hides the built-in storage

## 0.5.2

- Switching off works with the cable in: the player stays dark and charges, Play starts it, and pulling the cable out switches it off completely

## 0.5.1

- Switching off no longer asks to unplug a cable that is not there: the pin that tells was never switched on
- The startup sound is louder and higher, so that the small speaker can play it, and also comes with an own startup picture

## 0.5.0

- A startup sound, made by the player itself; Settings > Startup sound switches it off, and it is silent at volume 0

## 0.4.9

- Switching off: the Bluetooth module goes off first, and with the cable in it waits until it is pulled out

## 0.4.8

- Reads the built-in storage as the maker formats it, in blocks of 1024 bytes

## 0.4.7

- The built-in storage was refused on real players: its driver changes a few bytes of itself when a page needs a second try

## 0.4.6

- Plays from the player's built-in storage when there is no memory card (reading only, being tested)

## 0.4.5

- Installing also replaces the maker's startup logo with Nocturne's; `nocturne restore` brings it back

## 0.4.4

- Installing shows its progress on the player's own screen, and in steps on the computer; the player restarts by itself at the end
- If installing stops before anything was written, the player goes back to its own system instead of staying dark
- No white flash between the startup logo and Nocturne
- If the player freezes while the installer starts, it restarts by itself and the installer tries again

## 0.4.2

Every part was reviewed and tested again.

Playing and card
- A card failure no longer ends or skips the song: it goes on at the same place, also after the card was pulled out and put back
- Fixed: on exFAT, a loss of power while saving could hide the files after it in the folder
- Fixed: length and winding of several songs joined in one MP3 file; times of songs over 100 minutes
- A sound output that stays stuck restarts the player instead of leaving it frozen
- Play needs a steady press, so a bouncing button does not start or stop the music

Bluetooth
- Fixed: the player could take itself for connected and play to nobody; a restarting module could undo Disconnect
- "Forget device" takes the device off the list; clear words when headphones are off or none are found

Screens
- Music opens on the folder that is playing, Back on the song that is playing; long folder names scroll to the end
- Holding Back opens the power menu from a dark screen; "Battery low" lights the screen
- The sleep timer says when it switches off, and stands still in the recorder
- Pictures and themes: damaged pictures are left out, `theme.txt` may contain tabs and a byte order mark

Recorder
- Copes with slower cards; says when the card is full; headset keys pressed there no longer start the music later

Installing
- Installing says what is missing on the computer before it downloads anything, and names the command that gets it
- Every message says what to do next; a dark screen, a player that does not answer, and USB recovery are explained
- Fixed: a player with an unfinished installation can be finished on any computer
- Fixed: two unfinished players no longer get mixed up; two connected players are refused; no two runs at once
- Fixed: missing permission or another program using the player was reported as "no player found" after five minutes
- Fixed: downloads that were cut off, and Python without certificates
- `install.sh` does nothing if it was cut off itself, and cleans up when stopped

## 0.4.1

- Clearer icons: notes for Music, a cogwheel for Settings, the usual signs for Bluetooth, play and power
- Shuffle with Repeat all: a new random order in every round, never the same song twice in a row

## 0.4.0

- Music shows folders as tiles with covers; a song list opens inside them
- Full-screen visualizer driven by the sound: 24 pitches, the real waveform, beats and the place in the song
- Shuffle and repeat are separate settings, always shown while a song plays; M opens the song options
- Colors taken from the artwork, sleep timer, volume and messages that do not cover the song
- Bluetooth: reconnects after a drop and resumes; never moves to the speaker by itself; headphone buttons always control
  the music; switching devices takes one step
- Correct song lengths, winding by holding Next / Previous, shuffle without repeats, odd and damaged files handled
- Fixed: one odd button reading could restart the player into a blank recovery screen
- Fixed: USB traffic while the screen was being drawn could freeze the player
- No more gaps in the sound when changing screens; more sound queued ahead; card errors, removal and power loss while saving are survived
- Low battery warning; the place in the song is saved every five minutes
- Cancelling the power menu lets the music play on; the Bluetooth screen says how to disconnect
- A record of the last run is kept on the card and says how it ended, even after a loss of power
- Permanent installation, upgrade and restore, with a boot loader that falls back to the original system

## 0.3.0

First public version.

- New interface: Home with Music, Bluetooth and Now playing, smooth text, seven themes, own artwork
- Bluetooth: switches on, searches and highlights what it finds; reconnects to the last device; pauses when
  the connection drops; headset buttons and headphone volume
- Music keeps playing while other screens are open; continues where it stopped
- Live spectrum, folders of any size, shuffle and repeat, screen timeout
- Recorder with pause and marks
- Startup picture, wallpaper, colors and name can be changed from the microSD card
- A freeze or crash restarts the player by itself
- `nocturne` command and installer with automatic updates

Known limits: runs from memory only, plays MP3 and WAV from the microSD card only.
