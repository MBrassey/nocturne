# Names in every script

- [Where the letters come from](#where-the-letters-come-from) · [Strokes on whole pixels](#strokes-on-whole-pixels) ·
  [The typeface of Books](#the-typeface-of-books) · [How a text is drawn](#how-a-text-is-drawn) · [Memory and time](#memory-and-time) ·
  [Known differences](#known-differences) · [Tests](#tests)

## Where the letters come from

| | |
|---|---|
| In the system (`assets.c`) | ASCII, `ÆØŒŁĐÞÐßı…` and 17 marks (accents), with soft edges, in both sizes; signs like `¿` and `£` in the small one only |
| Put together (`glyphs.c`) | 307 Latin, Greek and Cyrillic letters with accents, from the letter and up to two marks |
| `os/art/letters.art` | 480 Greek, Cyrillic, Hebrew, Thai, Arabic and Persian letters (of the last two each look within a word), with the same soft edges, and the Japanese syllables; read one by one while drawing. Behind them are those [for Books](#the-typeface-of-books) |
| `UNICODE.FON` | all others up to U+FFFF, read in the same way |

Both files lie in the firmware image, and an [update](start.md#updates) brings the first one again. When the player starts, `glyphs_start()` looks
for them in the list of files (`image_file()` in `load.c`). In ours each letter has 64 bytes for the small and 64 for the bold font: how much of that is in use, the width, the place, and the
picture, packed like all others (`g_packed()`) and with the same tables. So these letters count a little when `mkassets.py` works out the
tables: every shade that they have is possible then. The table `scripts` says which letters there are, in the file's order. The Japanese ones have
a width of 12 and are rows of black and white pixels, as they stand among Chinese characters of the other file.

`UNICODE.FON` belongs to the original system. It has 33 bytes for each character, in the order of their numbers: 16 rows, of one byte or, in
letters wider than 8 pixels, of two, the leftmost pixel in the highest bit; and then the width. Without it, or if a letter cannot be read,
there is a box. Nothing of this file is part of the project.

`tools/mkassets.py` makes the pictures, `letters.art` and the table `accented` (which letter and which marks a capital letter is made of,
from what Python knows of Unicode); the small letters follow from the capital ones with FatFs's own table. Its accents are therefore the
same whether they are part of a letter or stand behind it.

## Strokes on whole pixels

Our letters are Noto Sans, Medium with 12 pixels and Bold with 15 (Books has [others](#the-typeface-of-books)). A stroke of the small ones is little more than a pixel wide. Where the
outline has it, it mostly lies between two columns. Both are gray then, in the next letter it is another gray, and a line looks uneven. So
`tools/strokes.py` bends each outline before it is drawn. `tools/outline.py` reads it from the font file, and measures how much of each pixel
it covers, with the library FreeType.

- **Level strokes** are put on the rows by the instructions in the font file. Those leave the columns alone.
- **Upright strokes** all get the same width, 1.2 pixels in the small font and 2.2 in the bold one, and go to the nearest place where one of
  their edges lies between two pixels. So each is one full pixel wide, or two, with at most one soft one beside it. What is between them
  follows in proportion.
- **A letter that looks the same from both sides** becomes exactly that. This is measured, but for M: in the font file its right stroke is
  thicker. Slanted strokes that meet in the middle, as in w and พ, meet on one pixel.
- **Accents** are the characters that the font has for them. They stand where they are in a letter that has them.
- **Nothing takes more room:** how far it is to the next letter is what the font file says, and no letter reaches further up or down.

With strokes of exactly one pixel the letters are sharper still, but weak where they are dark on a light row. Slanted strokes stay soft: w, W,
v, K.

**Dark on light**, as in the chosen row, letters look thinner than light ones on a dark ground, as the light swallows their soft edges. So a
dark color gets other shades for a small picture: 5, 8, 11 and 13 of 16 instead of 3, 6, 9 and 12 (`ART_DARK`, `alpha()` in `gfx.c`). With
these, as much light is missing as before the strokes lay on whole pixels, and the words are sharp all the same.

An Arabic letter at the end of a word may be wider than the 15 pixels that a picture can have: ص ض س ش. It is made narrower from its left end,
so that it still touches the letter before it.

## The typeface of Books

The pages of a book have letters of their own, as in print: Noto Serif, 80 percent as wide as it mostly is, so that a line holds as many of
them as of the others. A small letter is 8 pixels high (Medium), 10 (Large) or 7 (Small). `tools/serif.py` makes them, with their strokes on
whole pixels like all others, and it looks after one thing more.

**The distances between the letters.** A letter takes whole pixels, but it was drawn for, say, 6.4 of them. Rounded, each is a little
further from the next one or closer, and over a page that is what the eye stumbles over. So each letter is tried in a hundred ways: a pixel
wider or narrower, drawn by up to 6 percent wider or narrower, a little further to the left or right. The one that is taken has nearly as
much room at both sides as it was drawn with, and sharp strokes. In an English text two letters are now 0.18 pixels (Medium; 0.10 in Large,
0.21 in Small) from the distance that they were drawn with. With each letter only rounded that was 0.31 to 0.33.

| File, in the repository and in the image | |
|---|---|
| `os/art/book0.art` to `book2.art`, `NOCBFNT0.FNT`.. | what Books keeps in memory of one size, 4,096 bytes at most; they are numbered as in `books.h`. First come the heads of three fonts (`typeface.h`): for the text, for headings, which are a step larger, and for long headings, as large as the text and bold. Then come the letters of the text, without rare signs such as † and № |
| `os/art/letters.art` | behind the letters of all other scripts: all letters of these nine fonts, with Greek and Cyrillic. What is not in memory is read from there, one by one |
| `os/art/bookcap0.art` to `bookcap8.art`, `NOCBCAP0.FNT`.. | the letter that a chapter begins with, two lines high: for the three sizes A to Z and as many with accents as 5,120 bytes have room for, then the Greek ones for these, then the Cyrillic ones. The list in the first file says which there are, and how far beside them the text begins (`typeface_beside()`) |

`typeface()` makes a `struct font` of such a file, and with that `g_text()` and `g_width()` do what they do with the other two. A font for reading
has real quotes and dashes, and small figures for the number of a page (U+E010 to U+E019, and U+E01A for the percent sign): the signs of
`more`. What it has no letter for, such as Hebrew or Chinese, comes from the others, on the same base line (`base`). Ask `g_width()` how
wide a letter is: in a large font there is `plus` to be added to the numbers of a `struct glyph`, and a font for headings has none.

The font file is that of Google Fonts, in which weight and width can be chosen; `NOTO_SERIF=` says where it is, and `serif.py` where to get it.

## How a text is drawn

`g_text()` → `parts()` splits a text where its direction changes, by a small part of Unicode's rules: the first letter decides for the
whole, numbers go to the right in every script, signs belong to what is around them, brackets around letters of both directions to
the whole → `letters()` places one letter after the other → `letter()` takes all characters that make up one: accents, Thai vowels,
pieces of Korean syllables, voiced Japanese ones; it also picks the joined form of an Arabic letter → `picture()` draws it with `g_glyph()`,
`g_packed()` or, if it is made of black and white pixels, with `g_shape()`. That one softens the letter (outer corners weaker, steps of
slanted lines filled a little), thickens it for titles, and puts it on the line of our own ones.

What to know when drawing or measuring text:

- `g_text()` and `g_width()` may read the storage. So never call them from `wdt_feed()`, nor while a picture is being sent: the simulator
  stops then. While something is recorded they may read. Latin letters are never read.
- The accents of capital letters reach up to three rows above the text. The part of the screen that is redrawn when a text moves has to
  include them (`TITLE_Y` in `shell/shell.h`).
- A name on show needs `NAME` (128) bytes. Where a longer one is cut does not matter: half a character at the end is left out. Anything
  else that is no UTF-8 becomes one box.
- `g_leftward()` tells whether a text starts at its right end; `ui_text()` minds it by itself.
- `g_plain()` gives the capital letter without accents, for comparing names (`name_cmp()`).
- The lines of a sentence (`ui_lines()`) end at a space or a hyphen, and each sentence begins a new one. A period in front of a space ends a
  sentence there, also behind a number ("Left out: 3. Already there: 5"). So a date is nothing for `ui_lines()`: "29. Dez 2026", "29 ธ.ค. 2026".
- In Chinese, Japanese and Korean the lines end anywhere, but not before a comma or a period; in Thai, which has no spaces between its words,
  before one of the five vowels that only begin a syllable (`ui_ends()`).

## Memory and time

| | |
|---|---|
| Code and constants | `glyphs.c` has 3.2 KB, reading files of the image takes 180 bytes |
| Variables | 2,100 bytes in `EXTRA`: 1,840 for letters, which are 54 Chinese ones, as many as six names show, or about 70 others; the widths of the last 16 texts; the title on show |
| Stack | 900 bytes below `g_text()` while a letter is read, 1,400 when the first one is looked for; the MP3 decoder waits if less than it needs is left |
| Time | estimated 1 ms for a letter that is not in memory, and 2 if it lies in two sectors; `player_fill()` follows each. The test allows 4 ms and has no gap in the sound |

The letters lie in memory one behind the other, as each has another length. When there is no room for a new one, those that have not been
used for a round go and the others move together, so scrolling reads only what is new. A letter that could not be read keeps its box until
then too: a storage that fails is not asked again for each picture.

## Known differences

- Arabic has only one ligature, lam with alef. ى and ں are not joined to a letter behind them, which does not occur within words.
- A number next to a bracket that holds Hebrew or Arabic, in a Latin text, may stand on the other side of it than Unicode's rules want.
  In random mixtures of all this, 1 text of 80 differs.
- 224 rare Latin letters with accents (ǟ, ḁ, ģ), 36 Cyrillic ones of small languages (ӧ, ӣ) and old Greek ones come from the font
  file as a whole. In names from a Mac, ķ, ļ, ņ and ŗ have a cedilla below them instead of a comma.

## Tests

`tools/test.sh text`, or `sim/text_test.py` with parts of the names of its checks. `strokes` looks at the pictures of our own letters: full
pixels, both sides the same, widths, rows and bytes as they should be; `books` at those of the typeface for Books, and whether all letters of
our languages are in it; `joints` at every pair of joined Arabic ones. `sim/ourletters.py` unpacks them for that. The suite makes a font file of its own, in which each letter
shows its number, and reads the names back from the simulator's pictures. `sim/letters.c` tells which pictures `glyphs.c` puts where, for
comparing thousands of texts with Python's `unicodedata` and, if it is installed, FriBidi. With `ORIGINAL=` (the player's own firmware)
and `PICTURES=folder` it saves pictures with the real letters.

The simulator needs `SYSTEM=image` for letters that are not ours; `SYSREAD=` is how long a read takes, `sys:N` lets every Nth fail,
`reads:N` stops if there were more, and `BTNAMES=a|b|c` names the Bluetooth devices.

Not tried on a real player yet: scroll a list of Chinese or Korean names while a FLAC song from the built-in storage plays, and listen for
clicks; look whether a Cyrillic title moves smoothly.
