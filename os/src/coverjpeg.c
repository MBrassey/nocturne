/* Covers: the picture is a JPEG, and coverfind.c knows what it has. Makes the cover of it. See coverart.h. */
#define CHUNK 64
/* the scans are read side by side, and their tables lie before them */
#define PIECE_OF(number) (art.pieces > 1 ? (uint32_t)(cur - j.scan) % 4 : 0)
#define PLACE_OF(at) (cur && (at) < cur->data ? 4 : PIECE_OF(0))
static const struct scan *cur;
#include "coverget.h"
#define turned art.turned
#include "coverdraw.h"

#define heap LENT->tables
#define HEAP (int)sizeof(LENT->tables)
#define STAY 8
#define LONG 7
#define KNOWN 0 /* no scans with corrections */
#define PLACES 0
#define SLICE (4 * 96000)
#define MOST_CALLS 20000 /* more than a minute's work: no picture is worth that */
static ALWAYS int remembers(const struct comp *c) { return !c; }
static uint8_t again;
static int calls;
#include "jpeg_data.h"

static int work(int top)
{
	int r = begun();
	(void)top;
	if (r < 0)
		return FIND;
	if (r) {
		memset(co, 0, sizeof(co)); /* as every block leaves it for the next */
		cur = 0;
		calls = 0;
		LENT->mark = 0;
		art.pieces = j.nscan > 1 ? 4 : 1;
	}
	r = 0;
	if (drawn()) {
		drop_tables();
		r = cur && !load_tables() ? -1 : 0;
	}
	r = r ? r : jpeg_work(cycles());
	if (++calls > MOST_CALLS || (r > 0 && unit >= 0 && unit * 32 < now.w * 7 && dry)) /* less than most of it is there */
		r = -1;
	if (failed || r < 0)
		return over(-1);
	if (r)
		seal();
	return unit * 4 == now.w ? over(1) : GO;
}

COVER_HEAD(cover_jpeg) = { COVER_MAGIC, work };
