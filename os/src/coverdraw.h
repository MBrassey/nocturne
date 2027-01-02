/* From rows of pixels to the cover: 48x48 or 96x96 pixels in blocks (coverart.h). Shared by the parts that make covers.
 *
 * Four new rows at a time are added up in ACC (jpeg_rows.h). Two rows before them are kept, because a pixel is compared with its
 * neighbours (squeeze.h). So unit u has the rows 4 u + 1 to 4 u + 4 of the picture, and makes row u of the blocks. Two more behind them are
 * begun already. */

static struct { int w; } now;                    /* pixels, each way */
static struct block *to;                         /* the picture */
#define UNIT_ROWS 4
#define AHEAD 2
#define ROWS (2 + UNIT_ROWS + AHEAD)             /* -1 to 6 of the row of blocks */
#ifndef SMALL_ROWS
static uint32_t small_rows[ROWS * SMALL];
#define SMALL_ROWS small_rows
#endif
static uint32_t *rows;
_Static_assert(ROWS * 2 * SMALL * sizeof(*rows) == LARGE_ROWS, "size");
#define ACROSS now.w
#define ACC (rows + 2 * now.w)
#include "jpeg_rows.h"

#include "squeeze.h"

/* The unit is complete: a row of blocks goes to where the camera wants it. */
static void seal(void)
{
	int side = now.w, last = side - 1;
	if (unit >= 0) {
		if (!unit) /* above the picture is what lies at its edge */
			memcpy(rows, rows + side, (size_t)side * 4);
		if (unit * 4 + 4 == side)
			memcpy(rows + 5 * side, rows + 4 * side, (size_t)side * 4);
		for (int b = 0; b < side; b += 4) {
			float px[16][3];
			int x = 0, y = 0;
			for (int i = 0; i < 16; i++) {
				int at = b + (i & 3);
				x = turned & 4 ? unit * 4 + (i >> 2) : at;
				y = turned & 4 ? at : unit * 4 + (i >> 2);
				x = turned & 1 ? last - x : x;
				y = turned & 2 ? last - y : y;
				sharp(rows + ((i >> 2) + 1) * side + at, at, side, px[(y & 3) * 4 + (x & 3)]);
			}
			squeeze((const float (*)[3])px, to + (y >> 2) * (side / 4) + (x >> 2));
		}
	}
	memcpy(rows, rows + 4 * side, (size_t)side * 4 * (2 + AHEAD));
	unit++;
	fresh = lost = 1;
}

/* 1 = this is the first call for a new picture, -1 = it is not wanted any more */
static int begun(void)
{
	to = covers.job ? place() : 0;
	if (!to)
		return -1;
	if (!art.begin)
		return 0;
	art.begin = 0;
	now.w = covers.size;
	rows = now.w == SMALL ? SMALL_ROWS : lists_spare(LARGE_ROWS);
	unit = -1;
	fresh = lost = 1;
	return 1;
}

/* That was all: the cover is there (1), this picture is no good (-1), or the storage failed. */
static int over(int how)
{
	if (how < 0)
		art.from = art.nth + 1;
	art.stage = failed ? LOST : how < 0 ? START : MADE;
	return FIND;
}
