/* What is known about a JPEG file. Shared by those who show pictures (photos.c, coverart.h), with jpeg_head.h, which finds it
 * out, jpeg_data.h and jpeg_rows.h, which make the picture. They define before: CHUNK, so many bytes are read at a time; SCANS, so
 * many of a progressive file count; OURS: static, or where these variables are for several files; and j, if it is to be somewhere else. */

#define RAW 64
static uint8_t in[RAW + CHUNK + 8] __attribute__((unused)); /* what has been read */
static uint8_t was_ff __attribute__((unused)); /* 0xff before this */
OURS int unit;                    /* the rows being made, UNIT_ROWS at a time; -1: what is in the file before them */
OURS uint8_t fresh;               /* it is a new one */
OURS int org_x, org_y;            /* where they begin in the picture, at its new size */

/* A place in a scan: the bit in the file, what the next averages are added to (or eobrun), and the row of blocks */
struct place { uint32_t at; int16_t dc[3]; uint16_t row; };

#define TABLES 16
struct jpeg {
	uint32_t pos;                 /* read up to here */
	uint32_t high;                /* the height of a row of blocks, as the file groups them, 16 bits behind the point */
	uint16_t w, h, rows, dri, junk;
	uint8_t ncomp, nscan, ntable, progressive, adobe, jfif, single, rgb, hmax, vmax, odd;
	struct comp {
		uint8_t id, h, v, tq, n;  /* n: 1, 2, 4 or 8 pixels made from a block, each way */
		uint16_t wide, high;      /* blocks */
		uint32_t sx, sy;          /* the new size of a block, 16 bits behind the point */
	} comp[3];
	union {
		struct scan {
			uint32_t data;        /* where it begins */
			struct place at[3];   /* where this unit begins, the next one, and where reading goes on */
			uint16_t dri;
			uint8_t n, which[3];  /* colours: number | table << 2 | table << 4 */
			uint8_t ss, se, ah, al, tables, group;
		} scan[SCANS];
		struct {
			struct scan only;     /* the usual file: there is room to remember where */
			struct place seen[21];/* the units of the whole picture began, for when it is enlarged */
		};
	};
	uint32_t table[TABLES];       /* where they are; top 3 bits: which */
	union {
		uint16_t q[3][64];
		struct {                  /* the other kinds of files say all that matters at the start: */
			uint32_t data;        /* where the picture begins, */
			uint32_t mask[3];     /* for BMP: where red, green and blue are in a pixel, */
			uint16_t table;       /* where the colours are, */
			uint16_t colors;      /* how many, */
			uint8_t entry;        /* and how many bytes for each */
			uint8_t bits, rle, is_gif;
		} other;
	};
};
#ifndef j /* or it lies in memory that is lent: bookcover.c */
OURS struct jpeg j;
#endif
#define other j.other
OURS uint32_t thumb;              /* the small picture that cameras put inside; 1 = has been looked at */

/* the highest number that matters when a block becomes n x n pixels */
static ALWAYS int highest(int n) { return n == 1 ? 0 : n == 2 ? 4 : n == 4 ? 24 : 63; }
