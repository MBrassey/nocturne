/* What is remembered of each book. Books writes it (books.c), and the shelf tells from it how far one is, and begins with the last one (bookshelf.c). */
#ifndef A02_BOOKS_H
#define A02_BOOKS_H
#include <stdint.h>

/* A file (own_file()) with two records for each of 128 books. They are written in turn, one sector each time and nothing else, so
 * a loss of power leaves the other. The book that was not read for longest makes room for a new one; until all have been used, they
 * are taken one after the other. */
#define BOOK_PLACES "/A02BOOKS.CFG"
#define RECORDS 256u

#define BOOK_WAYS 8
#define TASTES 3 /* how the reader likes it, whatever the book: the letters, one of TYPES sizes, and that many more in the ones of the player; the colors; how fast
                  * pages turn */
#define TYPES 3
#define FONTS 2
#define PAGE_LINES { 9, 7, 10 } /* so many lines are on a page. What would fill 100 of them in the letters of the player, if no line had an end, takes: */
#define PAGE_TAKES { 139, 177, 121, 124, 166, 124 }
#define PACE_LEAST 250u          /* ms for a line: nobody reads faster, */
#define PACE_USUAL 1100u
#define PACE_MOST 6000u          /* and who takes longer does something else */
#define MARKS 99
struct book_record {
	struct head {
		uint32_t name, dir, size, turn; /* turn: counts up from one record to the next, whatever the book */
		uint8_t like[TASTES];
		uint8_t n;                      /* bookmarks */
		uint32_t place, back;           /* back: before the last jump */
	} h;
	uint32_t mark[MARKS];
	uint32_t page, pages, percent;          /* the number of the page at `place`; how many there are, * TYPES + the size of letters that these
	                                         * were counted with; so much has been read with it. 0: not known */
	uint32_t pace;                          /* so many ms this reader needs for a line. 0: not known */
	uint32_t way[BOOK_WAYS];                /* sums of the folders that lead to `dir`: so the shelf finds it again */
	uint32_t spare[9];
	uint32_t sum;
};
_Static_assert(sizeof(struct book_record) == 512, "a sector");

/* If there is no place for the file, the last books are remembered until the player is switched off, and so is the reader's taste. */
#define KEPT 4 /* books */
#define FEW 5  /* bookmarks of each */
struct books_kept {
	struct few { struct head h; uint32_t mark[FEW]; } book[KEPT];
	uint8_t like[TASTES], told; /* told: that this is so */
};
extern struct books_kept books_kept; /* books.c */

static inline uint32_t record_sum(const struct book_record *r)
{
	uint32_t h = 0x31423241;
	for (const uint32_t *p = (const void *)r; p < &r->sum; p++)
		h = (h ^ *p) * 16777619u;
	return h;
}

#endif
