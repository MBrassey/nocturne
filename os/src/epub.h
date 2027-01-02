/* What was made of an EPUB: a text that Books reads (epubapp.c). */
#ifndef A02_EPUB_H
#define A02_EPUB_H
#include <string.h>
#include "ff.h"
#include "library.h"

/* Its last bytes say which book it was made of, and that it is whole: they are written when all is there. If the converter makes something else of a book
 * one day, the mark changes with it.
 *
 * Right before them is its cover, as rows of blocks (blocks.h) as wide as the display: they may come later than the text, or earlier (bookcover.c).
 * Something shorter than a row may be left between both, the end of the text alone, or what the book is called, as long as there was no text. If there is
 * no row, the book has no cover. */
struct made_from {
	char mark[4] __attribute__((nonstring)); /* MADE_MARK */
	uint32_t size, sum;     /* of the book; of its last 512 bytes */
	uint32_t length;        /* of the text, from the beginning on; 0 = there is none yet */
};
#define MADE_MARK "EPB3"
#define BOOK_PATH (sizeof(file_dir) + sizeof(file_name))

/* It lies beside the book and goes wherever that goes (Files), as the marks of a recording do: NAME.A02 belongs to NAME.epub, and no list has such a file.
 * If nothing can be written there, it is with the books in the other storage. */
#define MADE_END ".A02"
/* Beside a text lies its cover, if it has one: NAME.cvr belongs to NAME.txt (tools/cover.py makes it). It is made in the same way, with no text */
#define COVER_END ".cvr"
enum { THE_FILE, TEXT_BESIDE, TEXT_AWAY }; /* the book itself; the text beside it; the text in the other storage */
#define AWAY(dir) (&"1:/Books"[store_of(dir) ? 2 : 0])
#define TEXT_NAME(path) strcpy(strrchr(path, '.'), MADE_END) /* that of the book becomes that of the text */

/* What a book is called if only the name of its file tells it: as everywhere (pretty_name()). But four digits in front belong to it, and are no number of
 * a song: "1984 - George Orwell" */
static __attribute__((unused)) void book_name(char *to, int cap, const char *name)
{
	int n = 0;
	while ((unsigned)(name[n] - '0') < 10)
		n++;
	n = n == 4 && name[4] == ' ' && name[5] == '-' && name[6] == ' ' ? 7 : 0;
	memcpy(to, name, (size_t)n);
	pretty_name(to + n, cap - n, name + n);
}

/* What the last bytes of the book add up to: its list of files, and where that is. buf: 512 bytes; 0 = they can't be read */
static __attribute__((unused)) uint32_t book_sum(FIL *f, uint8_t *buf)
{
	uint32_t sum = 2166136261u, n = 0;
	UINT got = 0;
	if (f_lseek(f, f_size(f) > 512 ? f_size(f) - 512 : 0) == FR_OK && f_read(f, buf, 512, &got) == FR_OK)
		for (; n < got; n++)
			sum = (sum ^ buf[n]) * 16777619;
	return got ? sum : 0;
}
#endif
