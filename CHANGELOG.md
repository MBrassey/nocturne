# Changelog

## Unreleased

- Music shows folders as tiles with covers; a song list opens inside them
- Full-screen visualizer driven by the sound: 24 pitches, the real waveform, beats and the place in the song
- Own icon set, colors taken from the artwork, sleep timer
- Bluetooth: reconnects after a drop and resumes; never moves to the speaker by itself; headphone buttons always control
  the music; switching devices takes one step
- Correct song lengths, winding by holding Next / Previous, shuffle without repeats, odd and damaged files handled
- Fixed: one odd button reading could restart the player into a blank recovery screen
- Fixed: USB traffic while the screen was being drawn could freeze the player
- More sound queued ahead; card errors, removal and power loss while saving are survived
- A record of the last run survives a restart and says how it ended
- Permanent installation, upgrade and restore, with a boot loader that falls back to the original system (in testing)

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

Known limits: runs from memory only (see the README), plays MP3 and WAV from the microSD card only.
