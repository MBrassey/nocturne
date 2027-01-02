/* What the pictures of films leave out if they have no tables of their own: the ones in the standard (annex K). Shared by those who show
 * them: mjpeg.c and shelf.c (film_jpeg.h). */
#ifndef A02_JPEG_USUAL_H
#define A02_JPEG_USUAL_H
#include <stdint.h>
#include <string.h>

/* How many codes there are of 1 to 16 bits: two tables for the first number of a block, two for the others */
static const uint8_t usual_counts[4][16] CONST(JPEG) = {
	{ 0, 1, 5, 1, 1, 1, 1, 1, 1 }, { 0, 3, 1, 1, 1, 1, 1, 1, 1, 1, 1 },
	{ 0, 2, 1, 3, 3, 2, 4, 3, 5, 5, 4, 4, 0, 0, 1, 125 }, { 0, 2, 1, 2, 4, 4, 3, 4, 7, 5, 4, 4, 0, 1, 2, 119 } };

/* What they mean, up to 162 of them. The longest codes stand for all that is left, in order. Returns how many there are. */
ALSO(JPEG) static uint32_t usual_symbols(int t, uint8_t *s)
{
	static const uint8_t first[2][43] CONST(JPEG) = {
		{ 0x01, 0x02, 0x03, 0x00, 0x04, 0x11, 0x05, 0x12, 0x21, 0x31, 0x41, 0x06, 0x13, 0x51, 0x61, 0x07, 0x22, 0x71, 0x14, 0x32, 0x81,
		  0x91, 0xa1, 0x08, 0x23, 0x42, 0xb1, 0xc1, 0x15, 0x52, 0xd1, 0xf0, 0x24, 0x33, 0x62, 0x72, 0x82 },
		{ 0x00, 0x01, 0x02, 0x03, 0x11, 0x04, 0x05, 0x21, 0x31, 0x06, 0x12, 0x41, 0x51, 0x07, 0x61, 0x71, 0x13, 0x22, 0x32, 0x81, 0x08,
		  0x14, 0x42, 0x91, 0xa1, 0xb1, 0xc1, 0x09, 0x23, 0x33, 0x52, 0xf0, 0x15, 0x62, 0x72, 0xd1, 0x0a, 0x16, 0x24, 0x34, 0xe1, 0x25, 0xf1 } };
	uint32_t named = t == 2 ? 37 : 43, n = t < 2 ? 0 : named, all = t < 2 ? 12 : 162;
	memcpy(s, first[t & 1], n);
	for (uint32_t v = t < 2 ? 0 : 1; n < all; v++) {
		uint32_t i = 0;
		while (t >= 2 && i < named && s[i] != v)
			i++;
		if (t < 2 || (i == named && (v & 15) && (v & 15) <= 10))
			s[n++] = (uint8_t)v;
	}
	return all;
}

/* The pictures in an AMV file have nothing but their data. What they are divided by are the numbers of the standard times 0.8, as a file
 * would have them: the number of each table before it */
static const uint8_t usual_q[130] CONST(JPEG) = {
	0, 13, 9, 10, 11, 10, 8, 13, 11, 10, 11, 14, 14, 13, 15, 19, 32, 21, 19, 18, 18, 19, 39, 28, 30, 23, 32, 46, 41, 49, 48, 46,
	41, 45, 44, 51, 58, 74, 62, 51, 54, 70, 55, 44, 45, 64, 87, 65, 70, 76, 78, 82, 83, 82, 50, 62, 90, 97, 90, 80, 96, 74, 81, 82, 79,
	1, 14, 14, 14, 19, 17, 19, 38, 21, 21, 38, 79, 53, 45, 53, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79,
	79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79, 79
};
#endif
