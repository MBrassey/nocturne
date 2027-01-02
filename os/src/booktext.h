/* How the letters of a text file are written. For books.c, and for bookshelf.c, which looks for the author of a book. Whoever includes this
 * has `b` with code, unit (bytes of the smallest piece), t0 and t1 (from where to where the text goes), and at(): the byte at a place, or
 * -1. LOADED and LOADED_CONST say where to put what is only needed when a file is opened, TEXT_HERE and TEXT_CONST where the rest goes. */
#ifndef A02_BOOKTEXT_H
#define A02_BOOKTEXT_H
#include <stdint.h>
#include <string.h>
#ifndef TEXT_HERE
#define TEXT_HERE
#define TEXT_CONST
#endif

enum { UTF8, LATIN, CYRILLIC, LITTLE, BIG }; /* code; the last two: UTF-16 */
#define NOTHING 0xfeffu /* a character that is not to be seen */

TEXT_HERE static int raw(uint32_t o)
{
	int a = at(o), c;
	if (b.unit == 1 || a < 0 || (c = at(o + 1)) < 0)
		return a;
	return b.code == BIG ? a << 8 | c : c << 8 | a;
}

/* What stands from 0x80 on in text files of old Windows: signs, and in the Cyrillic ones up to 0xbf all letters that are not Russian */
static const uint16_t west[32] LOADED_CONST = {
	0x20ac, 0x81, 0x201a, 0x192, 0x201e, 0x2026, 0x2020, 0x2021, 0x2c6, 0x2030, 0x160, 0x2039, 0x152, 0x8d, 0x17d, 0x8f, 0x90, 0x2018, 0x2019, 0x201c,
	0x201d, 0x2022, 0x2013, 0x2014, 0x2dc, 0x2122, 0x161, 0x203a, 0x153, 0x9d, 0x17e, 0x178 };
static const uint16_t east[64] LOADED_CONST = {
	0x402, 0x403, 0x201a, 0x453, 0x201e, 0x2026, 0x2020, 0x2021, 0x20ac, 0x2030, 0x409, 0x2039, 0x40a, 0x40c, 0x40b, 0x40f, 0x452, 0x2018, 0x2019, 0x201c,
	0x201d, 0x2022, 0x2013, 0x2014, 0x98, 0x2122, 0x459, 0x203a, 0x45a, 0x45c, 0x45b, 0x45f, 0xa0, 0x40e, 0x45e, 0x408, 0xa4, 0x490, 0xa6, 0xa7, 0x401,
	0xa9, 0x404, 0xab, 0xac, 0xad, 0xae, 0x407, 0xb0, 0xb1, 0x406, 0x456, 0x491, 0xb5, 0xb6, 0xb7, 0x451, 0x2116, 0x454, 0xbb, 0x458, 0x405, 0x455, 0x457 };
static uint16_t signs[64]; /* those of this book */

/* The character at *o, which moves on. 0 = the text has ended. Whatever ends a line is '\n', and all empty ones are ' '. */
TEXT_HERE static uint32_t next(uint32_t *o)
{
	int first = raw(*o), d;
	uint32_t c = (uint32_t)first;
	if (first < 0)
		return 0;
	*o += b.unit;
	if (c >= ' ' && c < 0x7f)
		return c;
	if (b.code == UTF8 && c >= 0xc2) {
		uint32_t n = c >= 0xf0 ? 3 : c >= 0xe0 ? 2 : 1, i = 0, v = c & 0x3f >> n;
		for (; i < n && ((d = at(*o + i)) & 0xc0) == 0x80; i++)
			v = v << 6 | (d & 0x3f);
		if (i == n && v < 0x110000) { /* else it is a letter of an older kind of text after all */
			*o += n;
			c = v;
		}
	} else if (b.code == CYRILLIC && c >= 0xc0) {
		c += 0x350;
	} else if (c >> 10 == 0x36 && (d = raw(*o)) >> 10 == 0x37) { /* two pieces for one character */
		*o += 2;
		c = 0x10000 + ((c & 0x3ff) << 10 | (d & 0x3ff));
	}
	if (c - 0x80 < 64)
		c = signs[c - 0x80];
	if (c == '\r' && raw(*o) == '\n')
		*o += b.unit;
	if (c == '\r' || c == '\n' || c == '\f' || c == '\v' || c == 0x2029)
		return '\n';
	if (c == '\t' || c - 0x2000 < 11 || c == 0x205f || c == 0x3000)
		return ' ';
	if (c == 0x202f)
		return 0xa0;
	return c < 0xa0 || c - 0x202a < 5 || c - 0x2060 < 16 || c - 0xfe00 < 16 || c - 0xd800 < 2048 ? NOTHING : c;
}

/* The text begins, perhaps with a mark that tells how its letters are written: then 1 */
static LOADED int text_begins(void)
{
	for (int i = 0; i < 64; i++)
		signs[i] = i < 32 ? west[i] : (uint16_t)(0x80 + i);
	b.unit = 2;
	b.t0 = 2;
	b.code = LITTLE;
	int mark = raw(0);
	if (mark == 0xfeff)
		return 1;
	b.code = BIG;
	if (mark == 0xfffe)
		return 1;
	b.code = UTF8;
	b.t0 = mark == 0xbbef && at(2) == 0xbf ? 3 : 0;
	return b.t0 > 0;
}

#define SAMPLE 3500 /* bytes; a little less than two readings bring */

/* If it did not (known: 0), so many places of the text tell it, which are so far apart. 0 = it is no text */
static LOADED int text_code(int known, uint32_t apart, int places)
{
	uint32_t from = b.t0, o, c;
	int n = 0, good = 0, bad = 0, odd = 0, le = 0, be = 0, high = 0, latin = 0;
	if (!known)
		b.unit = 1;
	for (; !known && places--; from += apart)
		for (o = from; o < from + SAMPLE && (int)(c = (uint32_t)at(o)) >= 0; n++) {
			int d = at(o + 1);
			le += !(o & 1) && !d && (c == ' ' || c - '\n' < 4);
			be += !(o & 1) && !c && (d == ' ' || (uint32_t)d - '\n' < 4);
			high += c >= 0xc0;
			latin += (c | 32) - 'a' < 26;
			uint32_t was = o;
			odd += next(&o) == NOTHING;
			if (c >= 0x80)
				o > was + 1 ? good++ : bad++;
		}
	if (known)
		;
	else if (le * 400 > n && le > 8 * be)
		b.code = LITTLE;
	else if (be * 400 > n && be > 8 * le)
		b.code = BIG;
	else if (odd * 10 > n)
		return 0;
	else if (bad > good)
		b.code = high > latin ? CYRILLIC : LATIN;
	if (b.code == CYRILLIC)
		memcpy(signs, east, sizeof(signs));
	b.unit = b.code >= LITTLE ? 2 : 1;
	b.t1 -= (b.t1 - b.t0) & (b.unit - 1u);
	return 1;
}

/* What headings begin with: four letters of each word, of Russian ones the last byte. The first ones all mean "chapter", the others may
 * also begin a sentence. */
#define CHAPTER_WORDS 24 /* bytes */
static const char chapter_words[] TEXT_CONST = "CHAPKAPICAPIHOOFROZD\x13\x1b\x10\x12"
	"PARTBOOKPROLEPILPREFINTRAPPETEILBUCHVORWLIVRLIBRDEELCAST\x27\x10\x21\x22\x1f\x20\x1e\x1b\x2d\x1f\x18\x1b";

#endif
