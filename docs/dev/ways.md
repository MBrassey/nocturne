# Ways through Music and values

What the listener sees of it is in the manual: [Buttons](../MANUAL.md#buttons), [Play music](../MANUAL.md#play-music).

## The bar below the folders

**Find music**, the last row of Music, opens the [Library](library.md). It looks like a row of a list and not like a folder, so nobody
takes it for one.

- `K_FIND` is the last entry of Music's top, in the window that holds the end of the list, and only if there is something to find. After
  an odd number of tiles in two columns `K_GAP` comes before it. So the bar always begins a row, and the arithmetic of the columns is the
  same for all; the buttons step over the gap. `ntiles` counts the entries without these two: covers are looked for only up to there.
- `entry()` puts it where a list has a row: with one or two folders at the bottom of the screen, and two tiles are a little flatter for
  it. With more it follows the tiles, with a sentence below it.
- The Library closes to where it was opened. `app_row.back` is `S_MUSIC` for the bar, and `folder_find()` reads the end of the list
  again.
- In More the Library is the first program, on a tile across the whole display: its name is too wide for a small one, and the other eight
  are four pairs. `gap()` says that nothing is beside it, as beside the bar of Music. So `sel` is one more there than the number of the
  program; only `more_row()`, `more_play()` and `app_begin()` have to know.
- The three programs behind it have the same numbers as the kinds of files that they show (`OF_FILES()`).

## Tiles or a list

- `grid` says how folders without songs beside them are shown: `AS_TILES`, or `AS_LIST` if there are more than `MOST_TILES`. That is a list
  as any other, only that Next and Previous do not open and close there: they would be doubles of Play and Back, and a way of 40 presses
  needs them more.
- They stop where a name begins with another letter than the one before it (`letter()`, without accents, as the names are ordered). The
  row that they reach becomes the first in sight, so what begins with that letter is below it.
- The hint comes only while somebody holds M or VOL, which is when it helps. A line that is always there would be in the way.
- A list has no covers, only the sign of a folder. So six names are in sight, and not four. What else there is, recordings and the photos
  or songs beside the folders, has the same small sign there as its tile would (`small_sign()`).

## What names have in common

- `find_shared()` in `library.c` looks through the names once, when a folder has been read, and `row_name()` gives the name for a row.
  Everything else, from the question before a song is deleted to the order of the list, goes by the whole name, `ent_name()`.
- What is left out ends at " - ", which is where artist and title are parted; the album may stand between them, and a number before or
  behind it. The songs "The Ocean" and "The Shadow" share a word, too, but each of them would be another name without it.
- If only a number would be left, as with the parts of an audiobook, the names stay whole. So does the name of a song that is alone.
- What names share may be so long that the first difference lies behind the end of the row: "Holiday in the sun part 1" and "... part 2".
  Then the rows begin with the last word that all share, "...part 1". The dots say that this is not the whole name.
- A number in front is not shown elsewhere: the order of the list says the same (`pretty_name()`). But if two rows, one below the other,
  would look the same without it, all songs of the folder keep theirs: in an audiobook, or with "01 - Symphony No. 5 - I. Allegro" and
  "02 - Symphony No. 5 - II. Andante". The number may also stand behind what all names share: "An Author - 01 - The title".
- So `find_shared()` goes through the names twice. First it looks for what all share up to a dash. Then it compares what the rows would show
  after that: whether two neighbors are the same for as many letters as a row has, and what all have in common.
- A playlist has songs of many artists, and shows whole names.

## An empty list

At the top it says how files get here, and inside a folder which ones it opens. If a file has been passed over in any folder, the top says
the latter, too (`other_files`, from `belongs()`): whoever has copied an EPUB would else read that there are no books yet. What lies at
the very top of a storage does not count, as the system keeps files there.

## Up and down in a row with a value

- `next_value(v, n)` in `shell/choices.c` leads from one of `n` values to the next, or to the one before if the button was Previous (`turn`). The
  settings and all programs ask it, so the buttons do the same everywhere. `light_step()` does it for the brightness. That ends at 2 and at
  10 instead of going around, or somebody who wants it brighter would suddenly sit in the dark. With Play it goes around, as Play knows
  only one direction.
- `has_value()` has a bit for each row of the settings, and of a song's menu, that has a value. In all others Previous is Back. So a new row with
  a value belongs there, too.
- The equalizer in the settings is no such row: Next opens it, and Previous goes back.
- The first limit of the volume is "Off", which is the loudest. So `SET_LIMIT` turns the direction around: Next makes it louder there, too.

## Tests

`sim/ways_test.py` presses all four buttons among one to seven folders and the bar (`ONLY=folders`), goes to the Library and back, with a
song from there and with nothing to find (`ONLY=search`), and through more folders than are read at once (`ONLY=many`). `ONLY=letters` jumps
from letter to letter both ways, around both ends, over the bar and in Photos, and checks where the list begins: with 21 folders.
`ONLY=value` steps each setting up and down through all its values, and past its ends. `ONLY=in_front` compares the rows with what they ought
to be, for names of many kinds. `ONLY=empty` reads what empty lists say.
