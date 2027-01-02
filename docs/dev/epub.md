# EPUB on the player

- [The text, and where it lies](#the-text-and-where-it-lies) · [From the archive to the text](#from-the-archive-to-the-text) · [What a
  chapter is](#what-a-chapter-is) · [Notes](#notes) · [Parts that take turns](#parts-that-take-turns) · [Memory for the
  tables](#memory-for-the-tables) · [Trouble](#trouble) · [Time](#time) · [Tests](#tests)

[Books](books.md) reads texts and nothing else. The first time an EPUB is opened, `os/src/epubapp.c` makes such a text of it, in the same
form as `tools/book.py` does it on a computer. From then on the book opens at once, and whatever Books can do with a text it can do with
this one: it knows of EPUB only which file it has to read (`its_text()` in `books.c`).

## The text, and where it lies

`Moby Dick.epub` gets the text `Moby Dick.A02` beside it. Only Files shows a file with such an ending. If the storage of the book cannot
be written, the text goes into the folder `Books` of the other one. Books looks at both places.

**Whole, or not at all.** The last 16 bytes of the text (`struct made_from` in `epub.h`) say how long it is, how long the EPUB is, and
what the last 512 bytes of that add up to. They are written when everything else is on the storage and the draft has gone. Without them,
or if the EPUB is another one now, the text does not count and is made anew. If this program should make another kind of text one day,
`MADE_MARK` has to change: then all are made anew.

**It goes where the book goes.** Files copies, moves, renames and deletes both, as it does with a recording and its marks (`find_beside()`
in `fileask.c`). Books deletes both, too, the EPUB first: if that can't be done, both stay. A computer knows nothing of that: if the book is deleted there, the text stays. It does no harm.

The place in the book, its bookmarks and its size in the file of places are those of the EPUB, so a new name or another folder change
nothing there.

## From the archive to the text

First everything goes into a draft, `A02BOOKS.TMP` at the top of the storage. It is gone when the text is complete, and also when
something went wrong. If the power goes, it stays until the next EPUB is opened. If the shelf has made [the cover](books.md#covers-of-epubs)
before the text, that is the first thing in the draft, and comes behind the text at the end.

| `stage` | what happens |
|---|---|
| `LIST` | looks for the list of the files, at the end of the archive |
| `PAPER` to `PACKAGE` | `META-INF/container.xml`, `META-INF/encryption.xml` and the main paper: title, author, files, the order of the pages |
| `FIND`, `FILES` | looks for all these in the archive, in one way through its list |
| `NEW_LIST`, `OLD_LIST` | the lists of contents: `nav` of EPUB 3, `ncx` of EPUB 2 |
| `PAGE_BEGINS`, `PAGE_READ` | the pages, from HTML to paragraphs, headings, and marks where a link was |
| `ROOM` to `RANKS` | puts the book in order: see below |
| `WRITE` | writes the text |

The draft is a row of pieces (`struct piece`): a paragraph, a heading, an entry of the list of contents, a name that something can lead
to. Each stage goes through it from the beginning, with 2.5 KB of it in memory, and needs nothing but tables beside that. So the size of a
book does not matter.

Most archives tell where their files are with numbers of 32 bits. A few programs write 64 bits, also into small books (ZIP64). Then these stand
in other places, and the usual ones may be all ones. `epub_zip.h` reads both, here and for the covers.

`tick()` does one small step after the other, some 20 ms at a time, and looks at the buttons in between. A page of 1 MB is no different
from many small ones: `epub_mark.h` takes the bytes one by one as they come out of `unpack.h`, and never goes back. It knows HTML as it
should be and as it is: names in capitals, attributes without quotes, elements that never end. What never ended in one page has ended with
it. Of more than 48 elements within each other the outermost is forgotten (`DEPTH`).

## What a chapter is

The list of contents of the book knows best: its entries are looked for at the places they lead to, and in the three pieces behind
(`matches()`, `contents()`). Then come the headings of the pages. The rest is in `epub_order.h`, in the order of `assembled()` in
`tools/book.py`:

- A heading right below "Chapter 5" is its name (`names()`).
- A list of the chapters in the text goes, for Books has its own (`own_lists()`), and so do headings that nothing follows.
- A book that does not say what it is called has the name of its file. Often that tells the author, too, and so do some titles: "Title - Author" or
  "Author - Title", his names in any order. He is taken out (`only_title()`), for he stands below the title.
- Title, author, publisher and "transcribed by" go from the first pages (`front()`), and the title goes where it stands above every
  chapter. But in a play the hero may be called like it: a heading with words below it stays.
- A level of headings is in the list of chapters if there are 2,000 letters or more between them on average (`ranks()`).
- If a book has no headings at all, paragraphs that say so are chapters: "Erstes Kapitel", "Chapter 5: The Lamp". If there are none of
  these either, the text is written without any marks, and Books looks for the chapters by [its own rules](books.md#the-text).

**Where it is not sure, the words stay**, as plain paragraphs. A heading that is missed does less harm than a sentence that is lost.

- A list right below a paragraph of more than 40 letters belongs to that: "There are three kinds of mills:". It stays, even if each of its
  lines comes again as a heading.
- A heading of more than 24 letters that nothing follows says something: "This is the end of the first stage of Pip's expectations".
- A line on the first pages is about the edition if that word is among its first four. "I hope you enjoy this new edition" is a sentence.
- A title that comes again in each chapter, such as "Exercises", stays if there is a smaller one right below it.
- Of a page that is mostly links, all that stands above the first of them stays: the title of a play above its own list of scenes, a motto,
  a glossary with its index below. If the paragraphs between the links have 300 letters or more, the links stay, too (`page_ends()`). Else a
  mark is left there, for "Contents" right above a list that is gone means nothing, and an entry that led into it leads nowhere
  (`headings()`, `gather()`).

What Project Gutenberg puts before and behind each book is left out, as is what is hidden, the numbers of printed pages, and pages that
are nothing but links. What stands in an `<object>` is read: it is there for those who cannot show the object.

## Notes

A link is a note if the book says so (`epub:type`, `role`), if its place leads back to it, or if that begins with the same sign. The note
goes behind the paragraph with the link, `[1] ...`, and away from where it was (`notes_of()`, `write_notes()`). Of two paragraphs that lead to
each other the note is the one that begins with its link, unless the book says which (`is_note()`): in some books the notes stand before
their text. These stay there, with their numbers. One with more than 1,000 letters stays where it is. Some books number the notes of each page
anew, and the note begins with both, `12:1`: only its own number counts (`link_over()`, `write_notes()`). If the table of places is full, so do
those that did not get one: in the largest history with 9,300 notes some of the last ones stand at the end of the book, with their numbers.
And so do those that one paragraph has beyond 24 (`NOTES`), and a note to a note.

In some books the name of a note stands at the end of the paragraph before it, where it was put for a page of paper. So a name that nothing
follows in its paragraph is in the draft twice, before that and once more behind it (`BEHIND`). The list of contents takes the first one. A note
is what comes after the second one, if it begins with the sign of the link (`look_behind()`).

## Parts that take turns

The program has 36 KB of code, more than three times as much as there is room for. So it lets no song play meanwhile: the place of the
decoders is free then, and all memory of a song. The song waits at its place and goes on when the book is open, or when the reader has
pressed Back. The radio has a place of its own there and plays on.

| | place | bytes |
|---|---|---|
| what is always there | where all programs are | 7,164 of 7,168 |
| `PAPERS` (`epub_papers.h`) | behind that | 3,548 of 3,584 |
| `WRITING` (`epub_write.h`) | the same | 2,788 of 3,584 |
| what the first two stages share (`epub_mark.h`, `unpack.h`) | the decoders' place, behind the radio | 5,592 of 5,632 |
| `PAGES` (`epub_page.h`) | behind that | 7,652 of 7,680 |
| `ORDER` (`epub_order.h`) | over these two; what it leaves is room for tables, 1,536 bytes at least | 11,696 of 11,760 |
| variables | where all programs have them | 13,808 of 14,000 |

`part()` loads what a stage needs. No part may call a function of another one: the linker looks at that (`NOCROSSREFS` in `os/link.ld`),
and `tools/test_parts.py` looks whether one could load another. In the simulator `HERE()` stops if a function runs whose part is not
there. A text that only one part needs goes there with `WORD()`.

## Memory for the tables

`unpack.h` was written for [PNG](photos.md#png), and is used here as it is; `borrow.h` finds the memory for both. While the pages are read
all of it is the window of 32 KB that the packed data may lead back to. Then the same slabs of 512 bytes are tables: the places that links
lead to, what the list of contents says, and the headings. `order_begins()` shares them out by what the draft has. There is room for 1,000
to 1,300 pages, 1,400 headings, 1,500 entries of the list of contents, and for 1,200 to 7,000 places that notes may lead to; with the
radio on it is a tenth less. Headings beyond that are in the text, but not in the list of chapters.

In a play each line may have to be compared with a thousand headings. So `names()` counts in `out`, which is not needed until the text is
written, how many headings there are for each of 2,048 sums (`LIKE()`). Where that is 0, nothing has to be compared.

If a recording begins, the memory is gone (`around_it()`), and a page says so. If a button on the headphones starts the song, that goes
first: the program ends, and the text is made the next time.

## Trouble

- **Locked** by a shop: `encryption.xml` names one of the pages. Fonts that are disguised do not matter, nor does a film that is locked.
- **A read that fails** says nothing about the book, whatever it looks like without these bytes (`fail()`): everything begins again, three
  times at most. Then "Open it once more". A storage that has gone may take longer than one turn to say so, so `tick()` does at least one
  step in each.
- **Damaged:** an archive without its list, or a page that cannot be unpacked: "Copy it once more". Bad HTML is no reason for that, it
  gives what can be read of it.
- **No room, or nothing can be written**: it says so, and what was written goes.
- **Only pictures**, as comics: there is nothing to read.
- **Back** ends it within a step. Nothing stays behind.

## Time

Counted on the emulated processor (`make -C os epub-speed FILE=book.epub`) at 144 MHz, two cycles for an instruction. The storage comes to
that.

| | EPUB, text | time | read, written |
|---|---|---|---|
| Alice in Wonderland | 184 KB, 145 KB | 0.7 s | 0.9 MB, 0.3 MB |
| Pride and Prejudice | 569 KB, 707 KB | 2.5 s | 3.6 MB, 1.4 MB |
| War and Peace | 1.8 MB, 3.1 MB | 11 s | 18 MB, 6.4 MB |
| All of Shakespeare | 2.8 MB, 5.3 MB | 23 s | 27 MB, 11 MB |

The longest step in 100 books takes 19 ms. No button is heard for as long, and 16 ms more: so long `tick()` goes on with one step after the
other. `TEXT=book.txt` keeps the text, which has to be the same as that of `sim/epub make`, unless a table is full.

## Tests

- `tools/test.sh epub`, or `sim/epub_test.py [seed [rounds]]`: `sim/epub.c` is the program without the rest of the player. Books made up
  there, whole, damaged, cut off, with reads that fail, a full storage, a recording that begins, Back at any moment (`epub fuzz`), and the
  power gone at every write, or a moment without an answer at any read (`epub power`). Then in the whole simulator: opened for the first and
  the second time, beside a song, from Files, on both storages, all sentences, and what becomes of the files.
- `make -C os arm-epub`, a part of `tools/test.sh arm`, reads a draft in any order on the emulated processor. The draft is looked at through
  a view of 2.5 KB, and whether a piece is in it is a sum of 32 bits there and of 64 on a computer: what goes over the end shows only here.
- `tools/test.sh convert` compares the texts of both converters, letter by letter, for each EPUB that `tools/test_book.py` makes. Beside those
  with a known result it makes pages at random, of all kinds of elements within each other: `SEED=2 ONLY=test_both tools/test_book.py 1000`
  makes 200 such books. `test_much()` has much of one thing: 600 links without a word, 60 elements within each other, 40 notes to one
  paragraph. `test_notes()` makes books with notes before the text and behind it, in all the ways above, and looks for each note and each
  paragraph: it is there once, and no other note stands behind a link. 80 books take 15 seconds; `SEED=2` makes others.
  `test_archive()` packs one book in some 100 ways: with numbers of either kind, something before it, and a comment of any length behind it.
- `sim/epub make BOOK.epub TEXT` makes the text of any book on the computer, `sim/epub draft BOOK.epub` shows the draft. With `LOG=1` it
  tells how long each stage takes.
- `sim/epub_shelf.py BOOK.epub...` is for real books. It reads them once more by rules of its own, and tells which words are missing in the
  text of the player, and how many chapters of the list of contents are there. It was made for 100 free ones: from Project Gutenberg, Standard
  Ebooks, Wolne Lektury, Wikisource and the samples of the IDPF, and files made with Calibre, Sigil, InDesign and LibreOffice. 99 of them open,
  and one says that it has only pictures. Of their 14.1 million words 2,900 are missing, beside numbers and lists of links: titles that come
  again, who has typed the text, printed lists of the chapters. 8,231 of the 8,435 entries in their lists of contents are chapters.
- Of the lines that `tools/book.py` makes of these books 96 percent are the same on the player. Most of the others are verses, which stay
  together here, and notes in very large books.

Not tried on a real player yet: how long the storages take; a book from the card while the radio plays.
