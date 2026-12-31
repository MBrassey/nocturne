# Books

- [The text](#the-text) · [Pages](#pages) · [What is remembered](#what-is-remembered) · [Below a short list](#below-a-short-list) ·
  [Memory](#memory) · [tools/book.py](#toolsbookpy) · [Tests](#tests)

`os/src/books.c` is the program: it finds books, sets pages and remembers places. It never has more than 4 KB of the file in memory.
`tools/book.py` makes a text with chapters of an EPUB, a PDF and other files. [`nocturne add`](send.md) runs it.

## The text

One line is one paragraph. If the first thing in a file is a `#`, headings are marked, as `tools/book.py` does it:

| | |
|---|---|
| `# Title` | the first line; then `#### Author`, if there is one: the title page |
| `# `, `## ` | a chapter, and one of a lower level: each begins a page and is in the list. Several in a row share a page |
| `### ` | the name of the chapter, right below its number |
| `#### ` to `###### ` | headings that are not in the list |
| an empty line | a change of scene |
| `* * *` | the same with a line of signs. Any row of such signs counts |
| `• ` | a point of a list |
| `[1] ...` | a footnote, as a paragraph after the one in which `[1]` stands |
| U+2028 | a new line within a paragraph: verses |
| U+00A0, U+00AD, U+200B | no break here; here with a hyphen; here without one |

A heading has at most 99 letters. A paragraph that begins with `# ` itself gets a no-break space after it.

Without marks, `study()` and `kind()` find out:

- **Broken lines.** If the next word had no room in at least 60 percent of all lines at some width, the lines were broken there, and
  are joined (in Chinese, Japanese and Thai without a space). A line that had room for the next word ends the paragraph, and an
  indented one begins a new one.
- **Empty lines.** If there is one between most paragraphs, it means nothing, and only two or more are a change of scene.
- **Headings.** A short line with nothing beside it that begins with "Chapter", "Kapitel", "Глава" or the like, a number or capitals
  after two empty lines, and 第三回. The short line right below is its name.
- **Encoding.** Bytes 0 where UTF-16 has them; else UTF-8 as long as most letters fit; else Windows-1251 if there are more high letters
  than Latin ones, or Windows-1252. What 0x80 to 0xBF mean there is put into a table (`signs`) when the book is opened.

**The list of chapters** always has only the beginning of a name in sight, so what tells them apart comes first (`chapter_name()`):
"CHAPTER II." and "The Lamp" become "2 The Lamp", and so do "Chapter 2: The Lamp", "2. Kapitel" and "Глава II". Without a number that it
can read it is "The Lamp · CHAPTER TWO", and without a name "CHAPTER II". A bookmark at the beginning of a chapter shows the same.
There is room for 512 chapters. When all are taken the lesser ones go, and after that every second one; but never while their list is on
show: the rest of the book waits until one has left it.

## Pages

A page depends on nothing but the file and the size of the letters. Whichever way one comes to it, it is the same.

To know where the page before begins, one has to start somewhere: at the *anchor*. There is one after every 16 KB (`SEG`), at the end of
the first paragraph that has more than 250 letters before it, counted from there, from the last `#` or 第 or from an empty line: so no
heading is separated from its text. If there is none for 4 KB, it is where there are most, or at a word in a line without an end. No page
goes over an anchor.
`page_at()` makes the pages from the last anchor to eight behind the place that is wanted, some 100 at most (165 with large letters), and
keeps where they begin, so the next page or one nearby costs only itself. What is remembered of a book is an offset in the file: with
other letters it is on another page, but the place is the same.

**No page is nearly empty.** Two rules see to that:

- A chapter begins a new page only if the one before it ends below `SHORT`, that is after four lines at least (five with small letters).
  Else it follows there, after a gap of 16 pixels, and so does "The End" (a chapter in the last 40 bytes) in any case. A heading right
  after another one never begins a page.
- If the last page before an anchor or at the end of the book has room for more than two lines, some pages before it leave it one line
  each (`segment.less`), or more if a chapter has just begun and there are not enough of them; `extend()` makes these anew. They are eight
  at most, which is why `page_at()` goes on so far (`AHEAD`): what is shown may not change any more.

What remains is a last chapter that is itself so short, and one that has only a line or two more than its first page, if that ends with
another heading.

**The title page** is what stands before the first chapter, if there are no more than four lines of text in it. Otherwise it is the title
with its author, if the text right below them has no room on the same page. When `set_page()` has found where it ends, it begins once
more: the first paragraph as the name of a chapter, all others less bright (`QUIET`), with three eighths of the free room above them.

`look_through()` does the same for the whole book in the time that is left, 8 ms in each round. It counts the pages between the
anchors (`pages`, 768 of them) and collects the chapters. "Page 312" is known as soon as it has come so far, "of 827" at the end.

`set_line()` breaks a line at the last space, hyphen or dash; between Chinese signs, but not before `」` or after `「`; within a word
only if the line would be less than two fifths full, before a vowel that follows a consonant and at least four letters
(`incomprehensibili-ties`), and never in a heading; and in a word without any such place where the room ends. `put()` writes in a
simpler or more beautiful way what the fonts lack: quotes, primes, ligatures. Dashes are drawn by `scene()`, and `_so_` loses its
strokes.

| | |
|---|---|
| Opening | about 90 ms of computing and 130 KB read, whatever the size of the file |
| Next page, with drawing it | English 12 ms, Russian 27, Chinese 20, Arabic 22; and about 1 ms for each letter that is read from the font file: a page of Chinese has up to 80 new ones |
| A jump | up to 110 ms, and 16 to 28 KB read |
| Longest time between two calls of `wdt_feed()` | 7 ms |

This was counted in the finished ARM code, at 1.5 clock cycles for an instruction, not measured on a player.

## What is remembered

`/A02BOOKS.CFG`, 128 KB, where `own_file()` says; if the player has none yet but the card does, that one. It is made in its full
size when something is saved for the first time. In it are 256 records of 512 bytes, two for each book. Each save writes one sector,
the older one of the two, and nothing else: neither the folder nor the table of the file system. So whenever the power goes away,
the place is the last one or the one before.

| Bytes | |
|---|---|
| 0, 4, 8 | sums of the book's name and of its folder, and its size |
| 12 | a number that rises with every save, whatever the book. 0: empty |
| 16 to 19 | size of the letters, look, speed, number of marks |
| 20, 24 | the place, and the place before the last jump |
| 28 to 423 | 99 marks |
| 424, 428, 432 | for the list: the number of the page; how many there are, times 3, plus the size of the letters that they were counted with; the percent. 0: not known |
| 508 | a checksum over all this. The bytes between are free |

A book is known by its name and either its folder or its size. If its size has changed, all places move in proportion. The book with
the lowest numbers makes room for a new one. Size, look and speed are taken from the record that was saved last.

It is saved 1.5 seconds after the last change, but while something is heard only if `nand_due()` allows it, and in any case when the
program is closed, which also happens when the player is switched off. When all pages have been counted, that is saved, too, but only if
it is news and there is a place to remember: who only looks into a book leaves nothing behind. Some cards need a fifth of a second for a
write now and then. A song has more than that in memory only when it has just read on, so the write waits for that moment (`well_fed()`),
some 50 ms at most with MP3 of 320 kbit/s. A FLAC file is too large for that: there such a card is heard. If nothing can be written,
`books_kept` in `EXTRA` has the last four books with five marks each.

Making the file takes several writes, so the song gets its turn after every second one at most: `f_unload()` writes what FatFs still
holds, and the search for room begins with a new sector of the table, because FatFs writes both copies of a sector again each time it
goes on to the next one. Beside a song of more than 100 KB a second the file is not made at all (`save_later()`); if the book is closed
before that song has ended, it is made then, and a slow card may be heard once.

## Below a short list

The large sign is drawn with the list, by `picture()` in `main.c`; its place and size are in `cover_top()`. The words are the work
of `coverbook.c`. This has nothing to do with covers, but it is work of the same kind, so it is one of the parts that take turns
where the wallpaper lies ([Covers](covers.md#parts-that-take-turns)): `cover_step()` runs it a few milliseconds at a time, a button
ends that at once, and a song reads on in between. `cover_top()` asks for it if the list has less than five rows; for a longer one
nothing is loaded.

It begins a quarter of a second (`SOON`) after the last button. First it goes through all rows: of a book it takes the size and
reads the first 4 KB for the author, in a folder it counts the books, or if there are none, the folders. Then it looks for the file
of places, first where `own_file()` says, then on the card, and goes through the records, eight at a time, up to the first pair that
was never written. With 128 books that takes 0.1 s, with a few no time at all. Last come those that are only in memory
(`books_kept`). Then everything is known, and whatever row is chosen next has its words at once.

- **The page** comes only from the record; no page is counted here. It is told if the file still has the same size and the letters
  are those of the record that was saved last; else it is the percent. If the file of places cannot be read, nothing is said to be
  new.
- **The author** (`find_author()`) is the second line if it begins with `####`, as `tools/book.py` writes it; or what follows
  "Author:" or, in the first twelve lines, "by", also in other languages; or the line below the title if a chapter or a paragraph
  begins soon after it. In the last two cases it must look like a name: two to five words with capital letters, or short small ones
  between them. No name is better than a wrong one. One in capitals is set in small letters. What is in brackets, as the years of a
  life, is left out. What has a colon is no name but the next thing that is told of the book: some files have nothing behind
  "Author:". With old Russian letters the search takes up to 27 ms (counted in the finished firmware, at 96 MHz), so the sound gets
  its turn after every line.
- How the letters of a file are written is found out as in the program: `booktext.h` belongs to both.

The part draws what it knows itself, in strips, so that a button waits for one of them at most, and `scene_list()` calls it
(`cover_tell()`) whenever the list is drawn. A name that is too long moves like that of the row.

## Memory

| | |
|---|---|
| Program | 10,636 of 10,752 bytes, with its words |
| Loaded when it is needed | 2,244 bytes, marked `LOADED`, its constants `LOADED_CONST`: what opens a book (`study()`, `prepare()`), and what the rows of a list say (`rows()`) |
| Variables | 13,896 of 14,000 bytes: 4 KB of the file, two pages of lines, 512 chapters, pages between 768 anchors |
| Below a short list | 4,284 bytes, and 5,196 of variables, where the wallpaper lies |
| Always there | 196 bytes in `EXTRA`; 80 for what is below a short list |
| Stack | at most 1,032 bytes of its own, below `open()` |

What is needed only at some keys is a file of its own in the firmware image (`NOCBOOK0APP`). `apart()` reads it into the buffer in which
all pictures are made (`strip`, 5,120 bytes) and calls it; nothing is drawn meanwhile: `sim/pages` stops if something is. It may use
everything of the program, but nothing of it may be called later, and nothing that draws may be called by it. So `rows()` only fills
`item`, and `scene_list()` draws that.

The options for this file in `os/Makefile` save some 400 bytes; they were found by trying.

## tools/book.py

`convert(path, out_dir, progress, code)` returns the path of the new file or raises `Problem` with a sentence for the reader.
`progress(what, part)` is called with 0 to 1. It needs Python 3.8 and nothing else.

Each kind of file has a function that puts paragraphs, headings, notes and links into a `Text`. What makes a book of that is the
same for all, and finds the title and the author, chapters by the list of contents, by the levels of headings or by their words, and
moves the notes. The list of contents goes, as the player makes its own, and so does what is said twice. A level of headings is only
listed if there are 2,000 letters or more between them on average.

Title and author are what the file says about itself. A plain text has them in a list above it ("Title:", "Author:") or in its first
lines, with "by" between them; else its name is the title. One in capitals is set in small letters, for it would need two lines more. The
new file is called after them.

It believes no file. An archive may have 20,000 files and 256 MB; nothing is unpacked to the disk; entities of XML are not replaced
by what the file says; nesting has a limit; and all work grows only in step with the length. Many books are not valid XML, so
`tags()` reads HTML and XML alike and never gives up. For a PDF, `pdftotext` tells the place and the size of each word, and
`pdf_text()` makes headings, paragraphs and notes from these.

## Tests

`tools/test.sh books`, or `sim/books_test.py [seed [texts]]` (`ONLY=pages` or `ONLY=part of a name` picks some):

- The names in the lists of chapters and bookmarks, for 22 kinds of headings, half of them also in a text without marks.
- `sim/pages.c` is `books.c` with the real fonts, `sim/reader.py` makes the same pages in a slow and simple way from the whole text. For
  random texts in many languages and all encodings each line has to be the same, forwards, backwards, and after jumps and changes of size,
  and no page may have less than four lines without a reason.
- Books of 50 MB, one line of 10 MB, damaged files, storages that fail, with any key at any time; a loss of power at every write.
- In the simulator, with a card, without one, and with one that is pulled out or fails: every screen, and songs that must have no gap.

`tools/test.sh convert`, or `tools/test_book.py [N]` (`ONLY=epub`, `pdf`, ...): makes books of all kinds and compares each letter of the
result; `sim/pages` has to find the same chapters. Then traps, and N damaged files, 1,000 if no number is given; `SEED=N` for others.
`SHOW=1` prints what became of the books.

- `ONLY=whole sim/books_test.py [FILE...]` takes some minutes and is not in `tools/test.sh`: whole books, page by page to the end and
  back, in all sizes. It makes up six, from an EPUB, with broken lines, in German, Russian and Chinese, and one of 10 MB, or takes these
  files. No page may be nearly empty, no line be cut or lie too low, and every letter has to be there once.
- The page below a short list is that of "Go to", also as the last of 128 books, with the places in the player, on the card or only
  in memory; not with other letters, for another file of that name, or below five rows. Beginnings of all kinds and encodings have
  the right author, or none; damaged ones do no harm.

Not tried on a real player yet: turn the pages of a Chinese book quickly while a FLAC song from the built-in storage plays; jump there and
back in a book of 20 MB; switch off right after turning a page, and look whether the book opens there; go up and down in a list of two
books while a FLAC song plays, a second for each.
