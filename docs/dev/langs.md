# Languages

- [Correcting a text](#correcting-a-text) · [A new text](#a-new-text) ·
  [What is translated, but no sentence](#what-is-translated-but-no-sentence) · [A new language](#a-new-language) ·
  [From the file to the screen](#from-the-file-to-the-screen) · [Memory and time](#memory-and-time) · [Tests](#tests)

The code has all texts in English. `lang/*.txt` has them in the other languages, one file each; `tools/mklang.py` collects, checks and packs
them; `os/src/lang.c` finds them on the player. [The manual](../MANUAL.md#language) tells how a language is chosen.

Every player starts in English, whatever the computer speaks that installs it. An update keeps the language that was chosen. Resetting the
settings brings back English. If the texts of a language cannot be read, all is in English until the next start. The row of the setting has
a globe and letters of three scripts beside it, and *English* is written like that in every list, for whoever has
[landed in a language they cannot read](../MANUAL.md#back-to-english-without-reading). Folders keep their names: *Music* is called that
everywhere.

## Correcting a text

Each language is a file in `lang/`, for any editor. A line has the English text, ` = ` and the translation:

```
Songs: _ = Titel: _
```

`_` stands where the player puts a number or a name; it may stand anywhere in the line. `{Back}`, `{Play}`, `{Next}`, `{M}` and `{VOL}` are
the signs of the buttons. There is little room on the screen, so `python3 tools/mklang.py` tells which text is too wide for its place, by
how much, which sentence needs more lines than there are, and what is missing. `lang/en.txt` explains texts that say little by themselves; a
remark of your own is a line with `# ` above a text. Below a short list, two lines are better than three: then there is room for the picture
of the row that is chosen, as in English.

No language was checked yet by somebody who grew up with it. Corrections are welcome.

## A new text

**Write it in English where it is used, and nothing else.** Whatever `g_text()`, `g_width()` or `ui_text()` gets, and so everything in
`ui.c`, is looked up if it is a constant of the system or of the open program; they know it by its address. What was read from a card or put
together in memory is drawn as it is.

Only what is put together needs help (`lang.h`), with room for `TR_ROOM` bytes:

| | |
|---|---|
| `tr_num(b, "Songs: _", n)` | a number in a sentence. The place of the number belongs to the text: other languages have another order of words |
| `tr_put(b, "Saved in _", name)` | the same with another text, which is translated too if it is one of ours. Both return where it ends |
| `strcpy(b, tr("Off"))` | one that is copied. What `tr()` returns is good until the next call |
| `tr_copy(s)` | the translation of a text that is no constant any more but a copy of one, as a message that waits until it is told |
| `MADE(b)` | something that was put together in another way: the simulator then looks after its width as well |
| `put_date(b, "W, S D", day)` | a date with the names of its day and month, in the order that is usual in the language |

- No sentences out of pieces: `"Off after "` + `"30 min"` cannot be said everywhere. Two whole sentences behind each other can.
- Rather `"Songs: _"` than `"_ songs"`: many languages have three or more forms for that. Where one and many differ in English there are two
  texts.
- Do not compare a text on the screen with a constant, and do not take its length: compare what it stands for.
- Never from `wdt_feed()`: what `tr()` returned to somebody else would change under their hands.
- The same text is translated once. If a program needs another word for it, its section in a catalogue may have a line of its own. For a
  text that means something else in one place, see `AGAIN` in `mklang.py`.
- Constants with letters that nobody reads (file names, signs of a format) go into `NO_TEXT`, the functions that take them into `CALLS`,
  whole sources without anything to read into `SILENT`. Lists of file endings, paths and formats are known.
- Leave room: German and Russian need about a third more than English. Where a text has less than what is around it,
  `FIT(&f_body, text, room)` tells the simulator (`ui.h`; for a sentence `FIT_LINES`); on the player it is nothing. A title has 93 pixels,
  and 81 if its page can be on show while the radio is recorded: the signs of Bluetooth and the sleep timer give way to it (`ui_status()`).

**Then it needs its translations.** A text that is in no list stops the build, and names the file it is in:

1. `python3 tools/mklang.py` takes the text into all catalogues, without a translation. Now it builds again, and the text appears in English.
2. Write the translations. `mklang.py --missing` lists what is left to do, `--check` tells what has no room. `tools/check.sh texts` fails until
   all languages have it.
3. `sim/lang_test.py` fails until it has seen the text: give it a way there in `WALKS` (buttons as for the simulator, `says("English text")`
   waits for one), or, if it cannot be brought about, a line in `UNSEEN` with one that stands in the same place.
4. `sim/lang_test.py --rooms` writes down how much room the text has: the narrowest of all its places (`lang/rooms.txt`). If a program with a
   word of its own has more, `WIDER` in `mklang.py` says so; whoever takes that word, too, is checked with the narrow place. If a number
   stands beside it that may have more figures than on the cards of the test, `FIGURES` in `lang_test.py` says how many.

A text that will only come with another change can be translated before: `SOON` in `mklang.py` has its source and how wide its place is. Its
memory is counted from then on. Once the source says it, the entry goes.

**Other words in English** for a text that has translations: `python3 tools/mklang.py --rename FILE`, with a line `old | new` for each. The
translations stay.

A new program is known by `APPS` in `sim/Makefile`, `SRCS` in `os/Makefile` and its number in `app.h`.

## What is translated, but no sentence

| | |
|---|---|
| Months and days | up to three forms, `мар\|Март\|марта`: short, alone, and in a date. If one is not there it is as the one before it; where there is only one, its first three bytes are the short form, as in English. So in other letters the short form has to be there, and `mklang.py` asks for it. `names.h` puts them together. A program gets only those that its orders of dates ask for: days for `W`, the form alone for `N`, the one in a date for `M`. Where dates are written in figures the short form is one: `11.\|Marraskuu\|marraskuuta` with the order `D.SY` is 28.11.2026 |
| `W, M D`, `S D, Y` … | the order of a date. The letters stand for the parts (`put_date()`), all other signs stay: `D. M Y` |
| `Jan _, #` … `Dec _, #` | the date of a photo, `_` for the day and `#` for the year: its part of the program has no room for more code |
| `M T W T F S S` | the days above a calendar, with spaces between them |
| `abcdefghijklm`, `nopqrstuvwxyz` | the letters for [new names](files.md#new-names), all of the language in their order, six in a line; the second text goes on where the first ends, and a letter with marks stands behind the one without. For languages written from the right each line is turned round, so that it reads from there. a to z come behind them by themselves if they are not among them. A language written with too many signs (Chinese) keeps a to z |

## A new language

Its code goes into `LANGUAGES` in `tools/image.py`, at the end, because its place there is the number that players remember, and its name
into `NAMES` in `tools/mklang.py`, where it is to stand in the list. The setting has 5 bits, and 31 of its 32 numbers are taken: there is room
for one more. With an empty file `lang/CODE.txt` `mklang.py` begins the catalogue. The player offers a language as soon as it has texts, but
`tools/check.sh texts` wants all of them. If it brings another kind of letters, add it to `ONE_EACH` in `sim/lang_test.py`.

`os/src/lang.h` says what people are used to in the largest country that speaks it: the time with am and pm (`AM_PM_IN`), and a week that
begins with Sunday (`SUNDAYS_IN`). A language brings both with it. Only if the clock did not tell the time as it is usual in the language
before, somebody wanted it so, and it stays. English with 24 hours has the week begin on Monday.

## From the file to the screen

`mklang.py` collects the constants from the sources and makes one file for the image (`os/parts/lang.bin`, `NOCLANG.BIN`). In it each
language has these blocks:

| | read by | |
|---|---|---|
| the system | `lang_load()` | the codes in which all texts of the language are written, and what may be on the screen at any time, such as messages and the menu of a song |
| the menus | `lang_app()` | what is there only while no program is open: Home, More, Settings, the lists of Music |
| each program | `lang_app()` | its texts, in the place of those of the menus until it closes |
| the power menu | `lang_power()` | in the same place while one of its pages is there: they cover everything else |
| the sentences of `help.c` | `say()` in `shell/help.c` | they go to where these are themselves while they are shown: beside them, in the memory of Music's list |

In the place of English, which needs none of them, are the names of the languages. Only the program that shows them (`langapp.c`) reads these.

In memory the codes come first, then the texts of the system, and those of the menus, of a program or of the power menu begin where these
end: so a language that needs more in one place may have less in the other.

**The codes** make texts half as long. There are up to 255, each with a byte or two in a table:

| Code | stands for |
|---|---|
| the lowest ones | a letter each: an ASCII one, or one of 128 neighbors, such as the Greek ones. The table says which 128 |
| the next few | a page of 255 letters. The byte behind such a code says which one it is |
| all others | two codes that often follow each other, which may stand for two others again; or a page and its byte, for a letter that is used often |

`Spelling` in `mklang.py` looks for the best ones: it takes the most frequent pairs, throws those away that are of little use, and tries again,
until the codes, the system and the largest of the other blocks have room together. More codes make the texts shorter but the table longer, so it
tries some lengths.

The texts of a block are sorted by a number made of the English one. `mklang.py` looks for a factor with which all these numbers differ, also
from those of all texts that are not in the block: so 8 bits and the place in the list are enough to know a text. Which texts of the system
belong to the menus is said by `MENUS` and `ABOVE` in `mklang.py`: the functions in which they stand, and what may lie over a program all
the same. A text that is wrongly among them appears in English over a program. What stands in any other function is always in memory: that is
never wrong, but takes room.

A sum over each block tells whether it was read well. After three tries it stays in English: only the program, or the menus, if only their
block is damaged. What they share with the system is in English then, too, so that no screen speaks two languages.

**When the player starts,** `lang_file()` looks for the file, once; that belongs to what only the start needs. The texts have the place where
the startup picture lies until then (`AFTER_PICTURE` in `hw.h`), so `lang_start()` may only be called after `picture_over()`, and has to be
before the first word appears. In English it reads nothing.

`own()` in `lang.c` knows where constants are: those of the system, of a program in its place, and of the Library, the Clock and Alarms, which
lie behind their variables. What it does not know stays English, and only on a real player, as the simulator has other places: so
`tools/test_nand.py` asks it about each such part. The parts that find covers and read about books belong to the system, though they are loaded: their texts are among
those of the menus.

## Memory and time

| | |
|---|---|
| Code that is always there | about 1,900 bytes: `lang.c` 800, the letters that are read from the image (`glyphs.c`, `load.c`), and the rest where texts are put together |
| Variables | 2,464 bytes under the startup picture: 2,304 for the codes and the texts, 160 for the one that `tr()` returned. Always there are 12 bytes in `.bss`, and in `EXTRA` 124 more than before for the letters |
| The largest of 31 languages | about 2,150 of 2,304 bytes for the texts (Greek), about 1,100 of 2,816 for the sentences (Greek): `mklang.py` prints both |
| In the image | 335,936 bytes: about 10,000 (Indonesian) to 12,200 (Greek) for each language |
| Time | to find and write out a text the processor needs 840 instructions on average in German, 1,000 in Greek. In a whole picture, where each strip asks again for its texts, that comes to an estimated 3 to 3.5 ms; in English, and for all names, to nothing |

`mklang.py` prints the figures of the third line, and fails when a language needs more than there is. Then either the room grows
(`lang.h`), if there is any left under the picture, or a function of the system goes to those of the menus (`MENUS`), or the longest texts of
that language get shorter: `ABOVE` and all that belongs to no program count twice, as they are there beside every program.

## Tests

| | when | what |
|---|---|---|
| `mklang.py --make` | in every build | each text of the sources is in the lists |
| `mklang.py --check`, `tools/check.sh texts` | before a merge | each has a translation in every language; none is wider than its place or needs more lines than there are; `_` stands in it; all its letters can be shown; months and days have their short forms |
| `sim/lang_test.py`, `tools/test.sh lang` | before a merge | what is on the screen, by going through every page |
| `sim/lang_test.py all` | before a release | the same in every language. It also finds places that a longer text needs, but that are not drawn anew |

`sim/lang_test.py` goes through all pages (`WALKS`) in English and in the languages of `ONE_EACH`: those with the longest words, and one for each
kind of letters. In all others it goes through every month and every day of the week, long and short (`DATES`). The simulator reports it
when

- a text is wider than its place, covers another one, stands over the edge, or needs more lines than there are,
- a letter has no picture, so that there is a box in its place, or a text was cut in the middle of a letter,
- something that has a translation appears in English, or something is on the screen that is in no list: in other letters than ours every
  Latin word that is neither a name (`NAMES`) nor in the translation itself.

Before that the test looks at damaged and missing files, reads that fail, the setting, how the time is told in each language, all letters, and
the lists themselves.

`sim/lang_test.py de ja` takes only these languages, `ONLY=clock` only the ways with that word in their names. `PICTURES=folder` saves the
screens; for Chinese and Korean it needs `ORIGINAL=`, the player's own firmware, as their letters are only in that.
