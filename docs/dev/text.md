# Names in every script

- [Where the letters come from](#where-the-letters-come-from) · [How a text is drawn](#how-a-text-is-drawn) ·
  [Memory and time](#memory-and-time) · [Known differences](#known-differences) · [Tests](#tests)

## Where the letters come from

| | |
|---|---|
| Our own (`assets.c`) | ASCII, `ÆØŒŁĐÞÐßı…` and 17 marks (accents) cut out of letters, with soft edges, in both sizes; signs like `¿` and `£` in the small one only |
| Put together (`glyphs.c`) | 307 Latin, Greek and Cyrillic letters with accents, from the letter and up to two marks |
| `UNICODE.FON` | all others up to U+FFFF, read one by one while drawing |

`UNICODE.FON` is one of the files in the firmware image of the original system, which `nand_system()` reads. It has 33 bytes for each
character, in the order of their numbers: 16 rows, of one byte or, in letters wider than 8 pixels, of two, the leftmost pixel in the
highest bit; and then the width. `find_file()` looks for the file by name and length in the image's list of files, at the first letter
needed. Without one, or if a letter cannot be read, there is a box. Nothing of this file is part of the project.

`tools/mkassets.py` makes the pictures and the table `accented` (which letter and which marks a capital letter is made of, from what
Python knows of Unicode); the small letters follow from the capital ones with FatFs's own table. Its accents are therefore the same
whether they are part of a letter or stand behind it.

## How a text is drawn

`g_text()` → `parts()` splits a text where its direction changes, by a small part of Unicode's rules: the first letter decides for the
whole, numbers go to the right in every script, signs belong to what is around them, brackets around letters of both directions to
the whole → `letters()` places one letter after the other → `letter()` takes all characters that make up one: accents, Thai vowels,
pieces of Korean syllables, voiced Japanese ones; it also picks the joined form of an Arabic letter → `picture()` draws it with `g_icon()`
or, from the font file, with `g_shape()`. That one softens the letter (outer corners weaker, steps of slanted lines filled a little),
thickens it for titles, and puts it on the line of our own ones.

What to know when drawing or measuring text:

- `g_text()` and `g_width()` may read the storage. So never call them from `wdt_feed()`, nor while a picture is being sent: the simulator
  stops then. While something is recorded they may read. Our own letters are never read.
- The accents of capital letters reach up to three rows above the text. The part of the screen that is redrawn when a text moves has to
  include them (`TITLE_Y` in `main.c`).
- A name on show needs `NAME` (128) bytes. Where a longer one is cut does not matter: half a character at the end is left out. Anything
  else that is no UTF-8 becomes one box.
- `g_leftward()` tells whether a text starts at its right end; `ui_text()` minds it by itself.
- `g_plain()` gives the capital letter without accents, for comparing names (`name_cmp()`).

## Memory and time

| | |
|---|---|
| Code and constants | `glyphs.c` has 2.9 KB |
| Variables | 1,852 bytes in `EXTRA`: 54 letters of 32 bytes, as many as six Chinese names show; the widths of the last 16 texts; the title on show |
| Stack | 1,280 bytes below `g_text()` while a letter is read (two sectors have to be in the main memory), 2,624 from `main()` on; the MP3 decoder waits if less than it needs is left |
| Time | estimated 1 ms for a letter that is not in memory; `player_fill()` follows each. The test allows 4 ms and has no gap in the sound |

A letter that is not on show any more makes room for a new one, but only when it has not been used for a round, so scrolling reads
only what is new. A letter that could not be read keeps its box until then too: a storage that fails is not asked again for each picture.

## Known differences

- Arabic has only one ligature, lam with alef. ى and ں are not joined to a letter behind them, which does not occur within words.
- A number next to a bracket that holds Hebrew or Arabic, in a Latin text, may stand on the other side of it than Unicode's rules want.
  In random mixtures of all this, 1 text of 80 differs.
- 224 rare Latin letters with accents (ǟ, ḁ, ģ), 36 Cyrillic ones of small languages (ӧ, ӣ), ΐ, ΰ and old Greek ones come from the font
  file as a whole. In names from a Mac, ķ, ļ, ņ and ŗ have a cedilla below them instead of a comma.

## Tests

`tools/test.sh text`, or `sim/text_test.py` with parts of the names of its checks. It makes a font file of its own, in which each letter
shows its number, and reads the names back from the simulator's pictures. `sim/letters.c` tells which pictures `glyphs.c` puts where, for
comparing thousands of texts with Python's `unicodedata` and, if it is installed, FriBidi. With `ORIGINAL=` (the player's own firmware)
and `PICTURES=folder` it saves pictures with the real letters.

The simulator needs `SYSTEM=image` for letters that are not ours; `SYSREAD=` is how long a read takes, `sys:N` lets every Nth fail,
`reads:N` stops if there were more, and `BTNAMES=a|b|c` names the Bluetooth devices.

Not tried on a real player yet: scroll a list of Chinese or Korean names while a FLAC song from the built-in storage plays, and listen for
clicks; look whether a Cyrillic title moves smoothly.
