/* The typeface that Books is read in, a file for each size: NOCBFNT0.FNT and so on, numbered as in books.h. tools/serif.py makes them. */
#ifndef TYPEFACE_H
#define TYPEFACE_H
#include "assets.h"

enum { FACE_TEXT, FACE_HEADING, FACE_LONG /* as large as the text, for a heading that would fill a page */, FACES };

struct typeface {
	uint16_t gl, art, more; /* where these are, in bytes from the beginning of the file. gl = 0: its letters are in letters.art alone */
	uint16_t set;
	uint8_t n, extra, height, base, bold, plus; /* as in struct font */
	uint8_t line, zero;     /* rows from one line to the next */
};

/* How such a file begins. The list is of the large letters that a chapter may begin with. Their pictures are in NOCBCAPn.FNT: n is the number of
 * the size for Latin letters, 3 more for Greek ones, and 6 more for Cyrillic ones (from U+0370 and from U+0400 on) */
struct typefaces {
	struct typeface is[FACES];
	uint16_t list, large; /* where it begins, in bytes from the beginning of the file; how many there are */
};
struct beside { uint16_t c; uint8_t in, zero; }; /* the letter, and how far from the margin the text beside it begins */
#define TYPEFACE_MOST 4096 /* bytes: no file is larger */

/* file: where one has been read to, at a multiple of 4; which: one of the above */
static inline struct font typeface(const void *file, int which)
{
	const struct typeface *is = &((const struct typefaces *)file)->is[which];
	const uint8_t *from = file;
	return (struct font){ .gl = is->gl ? (const void *)(from + is->gl) : 0, .art = from + is->art, .more = (const void *)(from + is->more), .set = is->set,
		.n = is->n, .extra = is->extra, .height = is->height, .base = is->base, .bold = is->bold, .plus = is->plus };
}

/* So far from the margin begins the text beside the large letter c. 0 = there is none of this one */
static inline int typeface_beside(const void *file, uint32_t c)
{
	const struct typefaces *is = file;
	const struct beside *one = (const void *)((const uint8_t *)file + is->list), *end = one + is->large;
	while (one < end && one->c != c)
		one++;
	return one < end ? one->in : 0;
}
#endif
