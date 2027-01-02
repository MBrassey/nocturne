/* What is known about a PNG file, and where the memory is in which it is unpacked: for Photos (photo_png.h, photo_room.h) and the covers of Music
 * (coverpng.c). png_head.h finds out what the file says, png_data.h makes the rows of the picture. */

#define SLAB 512
#define SLABS 64
#define WINDOW 32768u
#define GRAIN 16
#define MARKED (8 * GRAIN)                /* bytes for which one word of the marks stands */
#define AHEAD_OF_IT 8064                /* the way ahead goes so much farther than it has to; */
#define MARKS ((2 * WINDOW + AHEAD_OF_IT + MARKED) / MARKED) /* so many words are enough for that, and for 32 KB before it */
#define GROUP 2048
#define GROUPS (MARKS * MARKED / GROUP)
#ifndef NEAR
#define NEAR 10                         /* so many bits of a code are looked up at once: for bytes and lengths; */
#endif
#define FAR 8                           /* for distances */
#define PAST 5                          /* so many bytes may be missing at the end of a file */
#define NEW ~0u
#define LENGTHS 320 /* 288 for bytes and lengths, 32 for distances */

/* On the way through the packed data. The processor has short instructions for bytes that are not farther than 31 from the beginning of something, and
 * for words up to 124: so the order matters here. */
struct __attribute__((may_alias)) way {
	uint8_t state;          /* at the beginning; between two blocks; in one; behind the last */
	uint8_t last, past;     /* this block is the last; so many bytes were missing at the end of the file */
	uint32_t hold;          /* the next bits, */
	int have;               /* so many */
	const uint8_t *p, *end; /* what of the file is in memory */
	uint32_t at;            /* so many bytes have been unpacked */
	uint32_t copy, back;    /* so many more are the same as those that far before */
	uint32_t nth;           /* its block is this one of all */
	uint32_t pos, left;     /* the file goes on here; so many bytes of this piece of it are packed data */
	uint8_t *in;            /* a sector of it goes there, */
	uint8_t *length;        /* and there the lengths of the codes of its block: LENGTHS of them */
};
enum { FIRST_OF_ALL, BLOCK, AS_IS, CODES, END };
struct code { uint16_t count[16]; };
struct tables { uint16_t symbol[288], far[32], fast_far[1 << FAR]; }; /* and in a place of its own fast[1 << NEAR] */

struct __attribute__((may_alias)) png_file {
	uint8_t filter;         /* how this row is packed */
	uint8_t step;           /* bytes from pixel to pixel in `row`, at least 1 */
	uint8_t half;           /* 1: they have 16 bits, and only the upper 8 count */
	uint8_t thin;           /* the store has not room for all: there is a way ahead */
	struct way way;
	uint32_t store;         /* bytes in all slabs. Byte number n lies there at n - gap, if it is not before.. */
	uint32_t gap, whole;    /* ..this one: then png_place() knows */
	uint32_t seen;          /* so many have gone into rows */
	uint32_t skip;          /* so many bytes that are not looked at */
	uint32_t raw, x;        /* bytes of a row in the file; and so many of them are there, or NEW */
	uint32_t corner;        /* what was above, one pixel to the left */
	uint8_t *row;           /* the one before, and as far as that goes the new one. 4 bytes before it are 0, and 4 behind it nobody needs */
	uint32_t y, down;       /* this row is that one of the picture; so many are still to come */
	uint32_t built;         /* the tables are those of this block */
	uint16_t *fast;
	struct tables *t;
	uint32_t key;           /* this colour covers nothing */
	uint32_t *colour;       /* for each number: red, green, blue, and how much it covers */
	uint32_t *mark;         /* for each grain 4 bits: 0 = nobody needs it any more */
	uint32_t clean;         /* the marks are those of the bytes before this one */
	uint32_t sparse;        /* no byte before this one is in the store */
	uint32_t wide, high;    /* pixels */
	uint32_t across, rows;  /* of the last pass: pixels in a row, and rows */
	uint32_t data;          /* the piece that is looked at begins there in the file, later the first one with packed data */
	uint32_t code;          /* where the colours are in the file, */
	uint32_t clear;         /* and how much each of them covers, or the one that covers nothing; */
	uint16_t colors, clears;/* so many, and so many bytes */
	uint8_t depth, colours; /* bits of a number; what a pixel has: 2 = colours, 1 = a number for them, 4 = how much it covers */
	uint8_t bits;           /* of a pixel in the file */
	uint8_t passes;         /* 1: its pixels come in seven passes */
	uint8_t pieces;         /* so many have been passed over */
	struct code near, far;  /* bytes and lengths; distances: how many codes there are of each length */
	struct way ahead;       /* the other way: 32 KB further */
	uint8_t *slab[SLABS];
	uint16_t base[GROUPS];  /* so many grains lie before those of each 2 KB */
};

/* From its first byte on */
static ALWAYS void png_begin(struct png_file *f)
{
	struct way *w = &f->way;
	for (int i = 0; i < 2; i++, w = &f->ahead) {
		uint8_t *in = w->in, *length = w->length;
		memset(w, 0, sizeof(*w));
		w->in = in;
		w->length = length;
		w->pos = f->data - 4;
	}
	f->built = f->gap = f->whole = f->seen = f->clean = f->sparse = 0;
}
