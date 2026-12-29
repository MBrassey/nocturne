# Changelog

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
