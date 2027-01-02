# Credits

Nocturne started from **[A02-OS](https://github.com/TheWirelessPhoenix/a02-os)** (MIT), which mapped the
ATJ2157 hardware and wrote the display, microSD, audio, microphone and speaker-guard drivers and the recorder.

- [FatFs](http://elm-chan.org/fsw/ff/) by ChaN: FAT and exFAT file system (`licenses` / `os/lib/fatfs`)
- [minimp3](https://github.com/lieff/minimp3) by lieff: MP3 decoder (CC0)
- The AAC decoder is this project's own. The tables laid down in ISO/IEC 14496-3 (code books and bands) were taken, in another
  arrangement, from [FFmpeg](https://ffmpeg.org/)'s, whose decoder also serves as the measure in the tests
- The WMA decoder is this project's own, too. The tables of the format (code books, bands and the values of its curves) were
  taken from FFmpeg's, packed in another way (`os/src/wma_tables.h`)
- The Monkey's Audio decoder is this project's own. What the format demands, with two tables of 21 numbers (how often each number
  of steps comes), was learned from FFmpeg's decoder and from the [Monkey's Audio SDK](https://www.monkeysaudio.com/) by Matthew T.
  Ashland (3-clause BSD); the code of neither is included here
- Text is drawn with bitmaps made from [Noto Sans](https://fonts.google.com/noto), its sisters for Hebrew, Arabic, Thai and Japanese, and, in
  Books, Noto Serif (SIL Open Font License, `os/licenses/Noto.txt`)
- [actions_flash](https://github.com/ilyakurdyukov/actions_flash) by Ilya Kurdyukov documented the USB recovery
  protocol. Its code is not included here.
- [Rockbox](https://www.rockbox.org)'s firmware tool (GPL) decodes the maker's update on the user's computer. It is
  downloaded from there when needed and not included here.

This repository contains no vendor firmware or code. Not affiliated with AGPTEK or Actions Semiconductor.
