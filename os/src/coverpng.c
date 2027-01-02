/* Covers: the picture is a PNG. Makes the cover of it. See coverart.h.
 *
 * What is unpacked may repeat anything of the last 32 KB (unpack.h), so these have to be there. That much is only free while nothing sounds: more than half
 * of it lies where the decoder of a song has its memory (codec_mem), the rest where the sound goes out from (shared_buf), the row of the picture
 * behind that (more_buf), and what is added up from the rows in codec_more. Whoever starts a song or the radio takes it all without asking. That is
 * seen here before the next step, and all begins anew once it is quiet. */
#define ADDING ((struct adding *)(void *)codec_more)
#define SMALL_ROWS (codec_more + 576) /* behind that, */
#define PACKED (codec_more + 576 + ROWS * SMALL) /* and behind these a piece of the file */
#include "coverrows.h"
#include "codec.h"
#include "png.h"

static struct png_file png;
#define WITH_PNG
#define HEAD_PART
#define HEAD_CONST
#include "png_head.h"
#define IN_PART
#define IN_PART_CONST
static int row_ends(void);
#include "png_data.h"

#define MARK 0x3141592653589793u /* no file is that long */
#define MOST (80u << 20)          /* bytes, unpacked: no picture is worth more, */
#define MOST_BLOCKS 160000        /* nor more of these: with nothing in them that is half a minute */
#define FIRST (CODEC_MEM / SLAB)  /* so many slabs lie in codec_mem */
static struct {
	uint32_t mark, colour[256];
	uint16_t fast[1 << NEAR];
	struct tables tables;
	uint8_t length[LENGTHS], slab[SLABS - FIRST][SLAB]; /* the others */
} *const s = (void *)shared_buf;
#define BEYOND 3                  /* unfilter() reads so many bytes behind a slab */
_Static_assert(FIRST * SLAB + BEYOND <= CODEC_MEM && sizeof(*s) + BEYOND <= SHARED_BUF, "no room for what is unpacked");
_Static_assert(sizeof(struct adding) == 576 * 4 && (576 + ROWS * SMALL) * 4 + SLAB <= CODEC_MORE, "no room for the rows of a cover");

#define ROW_ROOM (MORE_BUF + sizeof(song_wide))
#define GROUND 0
#include "png_small.h"

/* The packed data begin: where all that is to lie */
static void begin(void)
{
	for (int i = 0; i < SLABS; i++)
		png.slab[i] = i < FIRST ? (uint8_t *)codec_mem + i * SLAB : s->slab[i - FIRST];
	png.store = WINDOW;
	png.way.in = (uint8_t *)PACKED;
	png.way.length = s->length;
	png.fast = s->fast;
	png.t = &s->tables;
	png.row = more_buf + 4;
	png.colour = png_numbers() ? s->colour : 0;
	png_colours(0);
	png_rows();
}

static int work(int top)
{
	int r = begun();
	(void)top;
	if (r < 0)
		return FIND;
	if (!nothing_sounds()) {
		art.stage = WAITS;
		return FIND;
	}
	if (r || s->mark != (uint32_t)MARK || song_file.fptr != MARK) { /* or somebody else has been here */
		art.begin = 1;
		begun();
		s->mark = (uint32_t)MARK;
		song_file.fptr = MARK;
		memset(&png, 0, sizeof(png));
		turned = 0;
		return GO;
	}
	if (png.down) {
		r = png_on();
		if (r == END) /* too early: what is missing stays black, unless it is much */
			r = unit * 32 < now.w * 7 || !row_done(high - y) ? -1 : 1;
	} else if (png.rows) {
		begin();
	} else {
		r = png_piece(art.is.size);
		r = r > 0 ? png_known() - 1 : r;
	}
	return failed || r < 0 || png.way.nth > MOST_BLOCKS ? over(-1) : r ? over(1) : GO;
}

COVER_HEAD(cover_png) = { COVER_MAGIC, work };
