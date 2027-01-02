/* The cover is a JPEG: a part of bookcover.c. What its head says is found out, and what of it can be passed over, as all the scans that do not matter at
 * this size; then it is made, four rows at a time. */

#define ALSO(which) PART_CODE(JPEG)
#define PART(which) PART_CODE(JPEG)
#define CONST(which) PART_TABLE(JPEG)
#define MOST_CALLS 12000          /* more than half a minute's work: no cover is worth that */
#define KNOWN 0                   /* no scans with corrections */
static ALWAYS int remembers(const struct comp *c) { return !c; }
#include "jpeg_head.h"

#define heap COVER->tables
#define HEAP (int)sizeof(COVER->tables)
#define STAY 8
#define LONG 7
#define PLACES 0
static uint8_t again;
#include "jpeg_data.h"

enum { HEAD, SKIP, DRAW };
static uint8_t stage;
static uint16_t calls;            /* so often a little of it was made */

static void jpeg_begins(void)
{
	HERE(JPEG);
	memset(&j, 0, sizeof(j));
	j.pos = 2;
	thumb = 1; /* nobody wants a small one */
	stage = HEAD;
}

/* All of it is known that counts at this size: how the picture is made of it, as wide as the display. 0 = that is no cover */
ALSO(JPEG) static int jpeg_fits(void)
{
	float by = (float)LCD_W / (float)j.w;
	int high = (int)(by * (float)j.h + .5f) / UNIT_ROWS;
	job.rows = high < MOST_ROWS ? high : MOST_ROWS;
	org_x = 0;
	org_y = 1; /* a row above those of the blocks: squeeze.h */
	new_size(by, by, 33000, 66000); /* two pixels of the picture for each new one, or for colour one */
	return high >= FEW_ROWS;
}

/* What the file says before its data */
ALSO(JPEG) static void head_on(void)
{
	int r = segment();
	if (!r)
		return;
	if (!j.nscan || !jpeg_fits()) {
		next();
	} else if (r > 0 && !enough()) { /* there are more scans */
		was_ff = 0;
		stage = SKIP;
	} else {
		scans_begin();
		pieces = j.nscan > 1 ? 4 : 1;
		memset(held, 0, sizeof(held));
		memset(co, 0, sizeof(co)); /* as every block leaves it for the next */
		drop_tables();
		cur = 0;
		unit = -1;
		fresh = lost = 1;
		again = 0;
		calls = 0;
		stage = DRAW;
	}
}

/* Until t0 is so long ago, or the next row of blocks is there */
ALSO(JPEG) static void draw_on(uint32_t t0)
{
	int r = jpeg_work(t0);
	if (r < 0 || ++calls > MOST_CALLS || (r && unit >= 0 && unit * 8 < job.rows * 7 && dry)) { /* it ends before most of it is there */
		next();
		return;
	}
	if (r)
		seal();
	if (unit == job.rows)
		job.stage = WRITE;
}

PART_ENTRY(JPEG) static void jpeg_goes_on(uint32_t t0)
{
	HERE(JPEG);
	if (stage == DRAW)
		draw_on(t0);
	else if (stage == HEAD)
		head_on();
	else if (skip())
		stage = HEAD;
}
#undef ALSO
#undef PART
#undef CONST
