# Books

- [The text](#the-text) · [Pages](#pages) · [What is remembered](#what-is-remembered) · [The shelf](#the-shelf) ·
  [Memory](#memory) · [tools/book.py](#toolsbookpy) · [Tests](#tests)

`os/src/books.c` is the program: it finds books, sets pages and remembers places. It never has more than 4 KB of the file in memory.
`tools/book.py` makes a text with chapters of an EPUB, a PDF and other files. [`nocturne add`](send.md) runs it.

## The text

Books reads texts. For an EPUB it reads the one that another program has [made of it](epub.md) (`its_text()`), and starts that program if there is none
yet, or if the EPUB is another one now.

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
  indented one begins a new one. So the line before an indented one does not count: where people talk, every second line may be one of those.
  Verses may be alike in length, too. But nearly all of them begin with a capital letter: more than four in five, and they stay lines
  (`verse()`). Of lines that somebody has broken 7 to 12 in a hundred do in nine languages, 38 in German. Where all letters are capitals
  that says nothing. What the player itself or `tools/book.py` has made (`made()`: a title, and no empty line below it) has no broken lines.
- **Empty lines.** If there is one between most paragraphs, it means nothing, and only two or more are a change of scene.
- **Headings.** A short line with nothing beside it that begins with "Chapter", "Kapitel", "Глава" or the like, a number or capitals
  after two empty lines, and 第三回 if the line does not end as a sentence does. The short line right below is its name.
- **Encoding.** Bytes 0 where UTF-16 has them; else UTF-8 as long as most letters fit; else Windows-1251 if there are more high letters
  than Latin ones, or Windows-1252. What 0x80 to 0xBF mean there is put into a table (`signs`) when the book is opened.

**The list of chapters** always has only the beginning of a name in sight, so what tells them apart comes first (`chapter_name()`):
"CHAPTER II." and "The Lamp" become "2 The Lamp", and so do "Chapter 2: The Lamp", "2. Kapitel" and "Глава II". Without a number that it
can read it is "The Lamp · CHAPTER TWO", and without a name "CHAPTER II". A bookmark at the beginning of a chapter shows the same.
There is room for 512 chapters. When all are taken the lesser ones go, and after that every second one; but never while their list is on
show: the rest of the book waits until one has left it.

## Pages

A page depends on nothing but the file and its letters. Whichever way one comes to it, it is the same.

**The letters** are made for books: [Noto Serif](text.md#the-typeface-of-books). `take_face()` reads a file with three fonts (`typeface.h`), for the text,
for headings and for long headings, and how far it is from line to line in each, when a book is opened and when **Font** or **Size** is changed. It comes by
way of `strip`, as no storage controller writes to where programs have their variables, and never while a part of Books is there. So a page holds nine lines
(Medium), seven (Large) or ten (Small). With **Sans** it is set in the letters of all other pages, with as many lines, and so it is if the
file can't be read. Then a chapter begins without a large letter.

To know where the page before begins, one has to start somewhere: at the *anchor*. There is one after every 16 KB (`SEG`), at the end of
the first paragraph that has more than 250 letters before it, counted from there, from the last `#` or 第 or from an empty line: so no
heading is separated from its text. If there is none for 4 KB, it is where there are most, or at a word in a line without an end. No page
goes over an anchor.
`page_at()` makes the pages from the last anchor to eight behind the place that is wanted, some 100 at most (165 with large letters), and
keeps where they begin, so the next page or one nearby costs only itself. What is remembered of a book is an offset in the file: with
other letters it is on another page, but the place is the same.

**Which pages are nearly empty:** only the last one of a chapter, which has the lines that are left, as in print. Two rules:

- A chapter (`# `) always begins a page, as in print. A heading below it in rank (`## `, `#### `) does so only if the text before it ends below `SHORT`, that
  is after four lines at least (five with small letters). Else it follows there, after a gap of 16 pixels, and so does "The End" (a chapter in the last
  40 bytes) in any case. A heading right after another one never begins a page without it.
- If the last page before an anchor or at the end of the book has room for more than two lines, some pages before it leave it one line
  each (`segment.less`), or more if a chapter has just begun and there are not enough of them, but never so many that they are nearly empty
  themselves; `extend()` makes these anew. They are eight
  at most, which is why `page_at()` goes on so far (`AHEAD`): what is shown may not change any more.

Besides, there is the page after which a long heading comes that has no room on it.

**No heading is divided.** All its lines are on one page, and two lines of text below them (`heading()`). If there is no room for that below what stands on the
page already, it begins the next one, and the number that belongs to it goes with it. Only if it is the first on its page and still too long, as one of 99 letters
in large letters is, it goes on over the page, and there, too, it looks like a heading (`goes_on()`).

**A name below a name.** If a heading of lower rank stands right below a chapter, it is the name that counts, and the chapter above it becomes its number, as small
as the text (`chapter_named()`). One that got smaller letters because it is so long keeps them. If it was longer than a page, the rest of it, at the top of the
next one, is that number.

**The title page** is what stands before the first chapter, if there are no more than four lines of text in it. Otherwise it is the title
with its author, if the text right below them has no room on the same page. The author stands on it however long the title is. When `set_page()` has found where it ends, it begins once
more: the first paragraph as the name of a chapter, all others less bright (`QUIET`), with three eighths of the free room above them.
A title that needs more than four lines is set in smaller letters (`FACE_LONG`), and so is any heading that needs more than six, or has a word that has no
room in a line.

`look_through()` does the same for the whole book in the time that is left, 8 ms in each round. It counts the pages between the
anchors (`pages`, 512 of them) and collects the chapters. "Page 312" is known as soon as it has come so far, "of 827" at the end.

`set_line()` breaks a line at the last space, hyphen or dash; within a word only if the line would be less than two fifths full, where a
syllable begins with a consonant and a vowel (`incomprehensibili-ties`), and never in a heading; and in a word without any such place where
the room ends. Behind a hyphen, a dash or three points it may end only if a letter follows and two signs stand before: so a quote that
closes what somebody says begins no line, and `1914/18` and `e-mail` stay whole. Two letters that begin a syllable together stay so
(`together()`: `de-gree`), and two letters alone never go to the next line (`disa-greeable`, but not `disagreeab-le`). Nor does a last `ed`
or `es` with the letter before it: that is no syllable in English, and `remembe-red` would be read as something else than `remem-bered`.

Chinese, Japanese, Korean and Thai: a line may end between any two signs, but none begins with `」`, `”`, `)` or a full stop, and none ends
with `「`, `“` or `(` (`holds()`).

`put()` writes in another way what the fonts lack: primes, ligatures. `_so_` loses its strokes. A single letter such as "a" or "I" goes to
the next line with the word that it belongs to, but not several in a row: words may be set with spaces between their letters. The lines of
a heading are of nearly one length: `takes()` counts how many there are in a field so wide, and the field gets narrower as long as that
number stays. How wide a letter is that the typeface does not have in memory, such as those of headings and of other scripts, is asked of
`glyphs.c`, which takes a while: so the last 32 are remembered (`measured_at()`). An Arabic letter has another look at the beginning, in
the middle and at the end of a word, mostly a much narrower one than alone: so each of its words is measured as a whole.

**A chapter begins as in print.** Its number is small and less bright (`NUMBER`), its name below is what counts, and the text begins with a
letter as high as two lines, in a dark red, as in old books. These large letters are in files of their own. `take_large()` reads the one that the page on
show needs, and it stands on the second line. Which letters there are, and how far from the margin the text beside each of them begins, is in the file of
the typeface (`typeface_beside()`): capital ones, so nothing changes in Arabic, Hebrew, Thai, Chinese, Japanese and Korean. And only where the paragraph
has three lines or more: a shorter one may be the first of a list, as that of the chapters at the beginning of many books.

**A page looks like paper.** A look (`looks`) has the color of the paper, of the ink, of paper on which a shadow lies (what is chosen in a list), and
a dark red for the first letter and the ribbon of a mark. All else is mixed of paper and ink, and nothing shines. The number 0 is `PAPER`, so whoever
never chose one reads on it; 6 is `PLAYER`, with the colors and the light of the theme. Where the other page of the open book would be lies the
shadow of the fold, six pixels wide (`scene_fold()`), on the left of odd pages and on the right of even ones. Text keeps 7 pixels on both sides. At the
foot (`scene_foot()`) are the number of the page and a thin line that shows how far one has read. If the number is not known yet when the page is
opened, it is on the next one: nothing moves while somebody reads.

**The leaf.** After Next or Prev the page comes in with the edge of the old one, which is bent and throws a shadow (`paper.h`). That takes 0.17 s, and
nobody waits for it: the page is set before, the first step is drawn at once, each one draws only what is new since the last, and a button that is
pressed meanwhile counts at once. Who holds it down sees no leaves, but page after page.

**Minutes.** "Go to" tells how many minutes are left in the chapter. `read_it()` takes the time from one page to the next, if it was turned with one press and nothing lay over it, and divides it
by the lines: so long this reader needs for one of them. Under a quarter of a second somebody is only leafing, above six seconds they do
something else: neither counts, and nor does a page with fewer than five lines, such as a title. Each page has an eighth of the say. A new
book begins with the pace of the last one. `minutes()` says nothing before the end of the chapter is known, and nothing above 99.

| | |
|---|---|
| Opening | about 90 ms of computing and 130 KB read, whatever the size of the file |
| Next page, with drawing it | English 12 ms, Russian 27, Chinese 20, Arabic 22; and about 1 ms for each letter that is read from the font file: a page of Chinese has up to 80 new ones |
| A jump | up to 110 ms, and 16 to 28 KB read |
| Longest time between two calls of `wdt_feed()` | 7 ms |

This was counted in the finished ARM code, at 1.5 clock cycles for an instruction, not measured on a player.

## What is remembered

`/A02BOOKS.CFG`, 128 KB, where `own_file()` says; if the player has none yet but the card does, that one. A book that is not in it is looked
for in the other storage, too (`recall_other()`): up to version 0.9.0 the file was always on the card. It is made in its full
size when something is saved for the first time. In it are 256 records of 512 bytes, two for each book. Each save writes one sector,
the older one of the two, and nothing else: neither the folder nor the table of the file system. So whenever the power goes away,
the place is the last one or the one before.

| Bytes | |
|---|---|
| 0, 4, 8 | sums of the book's name and of its folder, and its size |
| 12 | a number that rises with every save, whatever the book. 0: empty |
| 16 to 19 | the letters, look, speed, number of marks. The letters: 0 to 2 Medium, Large, Small, and 3 more with Sans. What an earlier version wrote there counts on |
| 20, 24 | the place, and the place before the last jump |
| 28 to 423 | 99 marks |
| 424, 428, 432 | for the shelf: the number of the page; how many there are, times 3, plus the size of the letters that they were counted with (0 to 2); the percent. 0: not known |
| 436 | the pace: so many milliseconds for a line. 0: not known |
| 440 to 471 | sums of the folders above its own, the closest first. By these the shelf finds the way to it |
| 508 | a checksum over all this. The bytes between are free |

A book is known by its name and either its folder or its size. If its size has changed, all places move in proportion. The book with
the lowest numbers makes room for a new one. Letters, look and speed are taken from the record that was saved last.

If the storage fails while a place is looked up, the book does not begin at its title page, or the next page would be written over the right
place. `known_by()` opens the file once more and looks again, three times at most, and so does the shelf with all the places (`recall()`).

It is saved 1.5 seconds after the last change, but while something is heard only if `nand_due()` allows it, and in any case when the
program is closed, which also happens when the player is switched off. When all pages have been counted, that is saved, too, but only if
it is news and there is a place to remember: who only looks into a book leaves nothing behind. Some cards need a fifth of a second for a
write now and then. A song has more than that in memory only when it has just read on, so the write waits for that moment (`well_fed()`),
some 50 ms at most with MP3 of 320 kbit/s. A FLAC file is too large for that: there such a card is heard. To look where one is, at the
chapters or at the marks, and to go back is no change (`settle()`): nothing is written, and the shelf still begins with the book that was
read last.

If nothing can be written, `books_kept` in `EXTRA` has the last four books with five marks each, until the player is switched off. That is
said once, and so that somebody can read it: over the page when no button has been pressed for 1.5 seconds, again over the next one if it
did not stand there for two, and at the latest when the book is left.

Making the file takes several writes, so the song gets its turn after every second one at most: `f_unload()` writes what FatFs still
holds, and the search for room begins with a new sector of the table, because FatFs writes both copies of a sector again each time it
goes on to the next one. Beside a song of more than 100 KB a second the file is not made at all (`save_later()`); if the book is closed
before that song has ended, it is made then, and a slow card may be heard once. The same holds if the card with the file is exchanged
during such a song, or if a write has failed: `save(SEEK)` takes a file that is there already, but makes none.

## The shelf

`bookshelf.c` shows a folder as one book at a time, a program of its own (`APP_BOOKSHELF`). What it shares with the
[shelf of Videos](videos.md#the-shelf) is in `shelf.h`: what there is in a folder, and in which order; how the buttons lead from one thing to
the next; how the name stands over the picture. So all of that is as it is described there: the name at once, the rest in small steps,
any button ends whatever is under way, and Play counts also if it comes before all is read.

1. `recall()` goes through the file of places, once, when the shelf opens: first where `own_file()` says, then in the other storage, eight
   records at a time, up to the first pair that was never written. What the first file says of a book counts more (`MORE`). Last come those
   that are only in memory (`books_kept`). With 128 books that takes 0.1 s.
2. `look_in()` reads the first 4 KB of the chosen book: its title, if it says one, and who has written it (`read_head()`).
3. `picture()` draws the cover, four times, each time brighter.

- **How long it takes** (`reckon()`) is the number of lines times the pace of this reader, the last one that was saved. If its pages have been
  counted, these are the lines of the pages that are left. Else they are made of the length of the text and of how wide the letters are at
  its beginning, and a tenth more for the lines that a paragraph does not fill.
- **The one that was read last** is on show if Books opens from More. The record has the sums of the folders that lead to it (`way`), eight at
  most, and `sought_for()` goes down through them. If that book is over, the one behind it comes first.
- **A folder** is a pile with the cover of the book that is on next there (`on_next()`): the one that was read last, the one behind it if that
  is over, or the first.
- **A cover** is a file beside the text, `NAME.cvr` for `NAME.txt`. `tools/cover.py` makes it, as large as it is on the display: 32 blocks in a
  row, each of 4 × 4 pixels in 10 bytes, two colors and for each pixel how much of each (`blocks.h`), 40 rows at most, and then the 16
  bytes of `struct made_from` (`epub.h`). So nothing has to be unpacked, and it is there after one reading of 13 KB. It begins below the
  title line, since a cover has words of its own at its top; what is too long is cut off below. Files and Books copy, move, rename and
  delete it with its text (`find_beside()` in `fileask.c`, `new_name()` in `namejob.c`, `away()` in `books.c`). That of an EPUB is in the
  file with its text, and [the player makes it](#covers-of-epubs) if nobody has.
- **Without a cover** a book has a solid (`emblem()`), by the sum of its name always the same one. The button that brings it sets it turning,
  to where the hand goes, and after three seconds it rests.
- **A title** has two lines at most (`set_title()`). If it needs more, its letters are smaller, and the name below it has the quiet color, so that
  both are told apart; the end of what is longer still fades out.
- **The author** is the second line if it begins with `####`, as `tools/book.py` writes it; or what follows "Author:" or, in the first twelve
  lines, "by", also in other languages; or the line below the title if a chapter or a paragraph begins soon after it. In the last two cases
  it must look like a name: two to five words with capital letters, or short small ones between them. No name is better than a wrong one.
  One in capitals is set in small letters. What is in brackets, as the years of a life, is left out. What has a colon is no name but the
  next thing that is told of the book: some files have nothing behind "Author:". The name of a file
  says both at once: `Title - Author`, as `nocturne add` writes it, or `Author - Title` if only what comes first can be somebody's name
  (`title_of()`). That has two words at least, no article, and small ones only if they belong to a surname or stand between several people.
  Four digits in front belong to the name (`book_name()`), "1984 - George Orwell", while all other numbers go, as in the list of songs.
  A text whose title is only the name of its file says no more than that name did (`is_its_name()`). Any other title that has the author in it
  loses him (`only_title()`): he stands below it.
- **A name that is too wide** gets initials, from its beginning on, until it has room (`with_initials()`): J. W. von Goethe, G. García Márquez,
  J.-J. Rousseau. The surname always stays. Several people, an office and letters without capitals stay as they are, and so does everybody
  in Hungarian, where the surname comes first.
- How the letters of a file are written is found out as in the program: `booktext.h` belongs to both.

**Two parts take turns** in the last 5 KB of the program, as on the other shelf: `bookshelf0` reads folders and places, tells what is chosen
and answers buttons, `bookshelf1` looks into a book and draws its cover.

## Covers of EPUBs

An EPUB that somebody has copied onto the card by hand has its cover inside, and often a name that says nothing, such as
`pg2701-images-3.epub`. So the player looks into it while it is on show (`bookcover.c`, `NOCBCOVRCOD` in the firmware image). The shelf loads that into
the place of the decoders (`make()`) if nobody has looked for the cover of this book yet (`made_of()`), if the book has been chosen for half a second,
and if nothing is to be heard. It works for some 10 ms at a time. The solid goes on turning, any button ends the work, and a song takes the
place of all this without asking: `maker()` knows by the first word of the place. Once the cover is there the shelf looks into the book again, and
the cover dawns as any other.

**Which picture it is.** The same as `cover_of()` in `tools/book.py` finds: the file with the property `cover-image`; the one that
`<meta name="cover">` names; the first picture on the page that the `guide` calls `cover`; a picture with a name like `cover.jpg`, in seven
languages; the first picture on the first page, if that has less than 200 letters. If that one is neither a JPEG nor a PNG, or it is too
large, the book keeps its solid, for another picture of it would be a wrong cover.

**What the book is called** and who has written it stands in the same paper. As long as the book was never opened, these two stand where its text will be,
so the shelf reads them there as it does with every text.

| `stage` | what happens |
|---|---|
| `LIST` | looks for the list of the files, at the end of the archive |
| `SEEK` | looks for one of them in that list |
| `READ` | the papers, or a page that may have the cover: with the same code as the converter, `epub_zip.h`, `unpack.h` and `epub_mark.h` |
| `UNPACK` | the picture, which nearly always is packed once more, goes to a draft: `A02BOOKS.TMP`, as that of the converter |
| `PICTURE` | makes it, four rows at a time, with what makes covers of songs |
| `WRITE` | writes it down |

**From a JPEG or a PNG.** What each of them needs is a part of its own; they take turns behind the rest (`part()`, `NOCBCOV0COD` and
`NOCBCOV1COD`). The first eight bytes of the picture say which one it is.

- **JPEG** (`bookcover_jpeg.h`; `jpeg_data.h`, `jpeg_rows.h`): first comes what it says about itself. Of one in many scans only those count
  that matter at this size. The others are passed over.
- **PNG** (`bookcover_png.h`; `png_data.h`, `png_small.h`, `rgb_small.h`): each new pixel is the exact mean of what it covers. What is clear
  lies on white, as paper is. The packed data may repeat anything of the last 32 KB, and these lie where those of the archive were. So there
  is no room for the cover in the memory of a song, and it is made where the sound goes out from (`shared_buf`), together with the row that
  is being unpacked: 6,588 bytes, enough for 2,193 pixels, or 1,645 of them if some are clear. For that the last three rows of blocks wait
  behind the program until all is unpacked. A chime takes that place without asking. So there is a mark before it: if that is gone, the picture
  begins anew from the draft.

**Where it stays.** In `NAME.A02`, right before the last 16 bytes (`epub.h`). So that file has the text, the cover, or both, and it does not
matter which comes first: the converter takes a cover that is there along (`keep_cover()`). If a book has none, that is noted in the same way, and
nobody looks for it again. All is written in one go. Until the file is closed its folder says that it is as long as before: if the power
goes, it is as it was, or it has the cover. The draft is deleted before that, so none stays behind: where there is no cover yet, the next
visit begins with the same draft.

**When it is there**, in the simulator, from the moment the book is chosen: after 1.75 s if the cover has 600 × 900 pixels, 2.5 s on a slow
card (4 ms a sector). One of 1,600 × 2,560 pixels in many scans takes 5 to 9 s, and a PNG of 1,600 × 2,400, as Gutenberg draws them, 2 to
2.5 s. Most of that is the draft. In nine books of Project Gutenberg, from 190 KB to 1.8 MB, every cover, title and author was right after
1.5 to 2.75 s.

## Memory

| | |
|---|---|
| Program | 10,752 of 10,752 bytes, with its words |
| Loaded when a book is opened | 3,120 of 5,120 bytes, marked `LOADED`, its constants `LOADED_CONST`: what looks at the text (`study()`, `prepare()`), and what looks up its place and saves it (`look_up()`, `saves()`, `closes()`) |
| Loaded for the lists | 3,624 of 5,120 bytes, marked `LATER`, its constants `LATER_CONST`: what the rows of a list and the lines of a panel say (`words()`), what buttons do there (`pressed()`), and what is rarely needed (`set_fonts()`, `thin_out()`). Its words are gone with it, so they are marked `WORD()` and copied, translated (`put_own()`) |
| Variables | 13,892 of 14,000 bytes: 4 KB of the file, two pages of lines, 512 chapters, pages between 768 anchors |
| The shelf: what is there all the time | 5,512 of 5,632 bytes |
| Its two parts, which take turns | 5,040 and 3,888 of 5,120 bytes |
| What makes covers of EPUBs (`bookcover.c`) | 11,412 bytes and 1,348 of variables, in the place of the decoders. Its tables lie in the memory of a song (`codec_mem`, `codec_more`, `more_buf`, `song_in`) |
| Its two parts, which take turns behind that | for a JPEG 7,252 of 7,680 bytes, for a PNG 3,496 and 4,032 of variables |
| Its variables | 12,528 of 14,000 bytes: 6 KB for the names of a folder, and then for what is made of a cover; 4 KB of places or of a book |
| Always there | 196 bytes in `EXTRA` (`books_kept`) |
| Stack | at most 1,032 bytes of its own, below `open()` |

What is needed only at some keys is in two files of the firmware image (`NOCBOOK0APP` and `NOCBOOK1APP`). `apart()` reads one of them into the
buffer in which all pictures are made (`strip`, 5,120 bytes) and calls it; nothing is drawn meanwhile: `sim/pages` stops if something is. It may
use everything of the program, but nothing of it may be called later, and nothing that draws may be called by it. So `words()` only fills `item`,
and `scene_list()` draws that; and `pressed()` only says what is to be done (`THERE`, `TURN`, `ASK`), and `key_apart()` does it.

The options for this file in `os/smaller.mk` save some 400 bytes.

## tools/book.py

`convert(path, out_dir, progress, code)` returns the path of the new file or raises `Problem` with a sentence for the reader. Only what the
archive itself tells is called damaged (`DAMAGED`). If the program gives up for another reason (`STRANGE`), the fault may be its own, and it
says so.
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
- What the shelf says: of a new book the time that its lines take, within 12 percent; of one that was begun exactly the time for the pages
  that are left, also as the last of 128 books, with the places in the player, on the card or only in memory, and with other letters. It
  begins with the book that was read last, or with the next one if that is over. Beginnings of all kinds and encodings have the right
  author, or none; damaged ones do no harm.

Not tried on a real player yet: turn the pages of a Chinese book quickly while a FLAC song from the built-in storage plays; jump there and
back in a book of 20 MB; switch off right after turning a page, and look whether the book opens there; go from book to book on the shelf
while a FLAC song plays, a second for each.
