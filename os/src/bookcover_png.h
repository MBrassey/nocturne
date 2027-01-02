/* The cover is a PNG: a part of bookcover.c.
 *
 * What is packed in it may repeat anything of its last 32 KB, as in the archive, and these lie in the same place. So the cover is made where the sound
 * goes out from (shared_buf), together with the row of the picture that is being unpacked. A song or a chime takes that without asking: then the
 * mark before it is gone, and the picture begins anew. To leave more room for the row, the last rows of the cover wait behind this code until all is
 * unpacked. The colours that its numbers may stand for lie over the paths of the other files that may have a cover: if this one is no good the book
 * has none. */

#define MOST (24u << 20)          /* bytes, unpacked: that takes some ten seconds, and no cover is worth more; */
#define MOST_BLOCKS 50000         /* nor more of these: there may be nothing in them */
#define MARK 0x504e4721u          /* a chime begins there, and is the same on both sides: it never leaves this */
#define LATE 3                    /* rows of the cover */
static struct shared { uint32_t mark; struct block block[(MOST_ROWS - LATE) * WIDE]; uint8_t row[]; } *const shared = (void *)shared_buf;
static struct block late[LATE * WIDE] PART_VARS(PNG);
#define ROW_ROOM (SHARED_BUF - sizeof(struct shared))
#define GROUND 0xffffff           /* as on paper, and as tools/cover.py has it */
_Static_assert(sizeof(PAPERS->path) >= 256 * sizeof(uint32_t), "no room for the colours");

#undef IN_PART
#undef IN_PART_CONST
#define IN_PART PART_CODE(PNG)
#define IN_PART_CONST PART_TABLE(PNG)
#define HEAD_PART PART_CODE(PNG)
#define HEAD_CONST PART_TABLE(PNG)
#define SMALL_PART PART_CODE(PNG)
#include "png_head.h"
SMALL_PART static int row_ends(void);
#include "png_data.h"
#define DOWN (job.rows * 4)
#define MOST_ACROSS LCD_W
static uint32_t added[2 * 3 * LCD_W] PART_VARS(PNG);
#define ADDING ((struct adding *)(void *)added)
#include "rgb_small.h"

/* As wide as the display. 0 = that is no cover */
SMALL_PART static int lay_out(void)
{
	if (high / wide > 99)
		return 0;
	scale = ((uint32_t)LCD_W << 16) / wide + 1;
	org_x = org_y = 0;
	uint32_t down = high * scale >> 18;
	job.rows = down < MOST_ROWS ? (int)down : MOST_ROWS;
	memset(ADDING, 0, sizeof(*ADDING));
	y = 0;
	return down >= FEW_ROWS;
}
#include "png_small.h"

static void png_begins(void)
{
	HERE(PNG);
	memset(&png, 0, sizeof(png));
	finds_window();
	png.slab[WINDOW / SLAB - 1] = (uint8_t *)(rows + 6 * LCD_W); /* here rows has no more. unfilter() looks at 3 bytes behind: so something has to be there */
	shared->mark = MARK;
	job.block = shared->block;
	job.late = late;
	job.early = MOST_ROWS - LATE;
	unit = -1;
	fresh = lost = 1;
}

/* The packed data begin */
SMALL_PART static void png_data(void)
{
	png.row = shared->row + 4;
	png.way.in = PAPERS->in;
	png.way.length = PAPERS->length;
	png.colour = png_numbers() ? (uint32_t *)(void *)PAPERS->path : 0;
	png_colours(GROUND);
	png_rows();
}

PART_ENTRY(PNG) static void png_goes_on(void)
{
	HERE(PNG);
	int r = 0;
	if (shared->mark != MARK) {
		png_begins();
	} else if (png.down) {
		r = png_on();
		if (r == END) /* too early: what is missing stays black, unless it is much */
			r = unit * 8 < job.rows * 7 || !row_done(high - y) ? -1 : 1;
	} else if (png.rows) {
		png_data();
	} else {
		r = png_piece(limit - origin);
		r = r > 0 ? png_known() - 1 : r;
	}
	if (r < 0 || png.way.nth > MOST_BLOCKS) {
		no_good();
	} else if (r) {
		memcpy(shared->row, late, sizeof(late)); /* right behind the others */
		job.stage = WRITE;
	}
}
