/* The pictures of a film: JPEG, from memory straight into the strips that go to the display (mjpeg.c). A decoder like the ones for
 * songs: player_film() brings it into memory first, to where those are. */
#ifndef A02_MJPEG_H
#define A02_MJPEG_H
#include <stdint.h>

void mjpeg_open(void); /* before the first picture of a film: its memory is anything */
/* One picture: mjpeg_head() or mjpeg_bare(); if `stale`, set to and at, and mjpeg_fit(); mjpeg_begin(); mjpeg_row() while it returns 1. */
extern struct mjpeg {
	const uint8_t *p, *safe; /* its next byte. Past `safe` there may be too few in memory for a block: film_more() */
	uint32_t bits, used;     /* the next 32 bits, and how many of them are used up */
	uint32_t over;           /* bytes that were wanted behind its end */
	int stale;               /* its size, or how it is made, is not that of the one before */
	struct way {             /* along its lines, and down */
		int of, unit;        /* pixels in the file; so many are packed together */
		int to, at;          /* pixels on the display, 2 at least, and where they begin: both even. No unit may take more than 32 */
		int back;            /* it runs from right to left, or upwards */
		int n, pos;          /* of the unit in work: its pixels on the display, and where they begin */
		int skip;            /* so many of the unit are outside the picture, before it */
	} way[2];
} mjpeg;

/* Reads what a picture begins with. Returns what follows; 0 = it is not one for this decoder. */
const uint8_t *mjpeg_head(const uint8_t *p, const uint8_t *end);
void mjpeg_bare(int w, int h);                        /* the ones in an AMV file have no head */
void mjpeg_fit(int turned, int back_x, int back_y);   /* turned: its lines run down the display */
void mjpeg_begin(const uint8_t *p, const uint8_t *safe);
int mjpeg_row(void);                                  /* the next row of units goes to the display. 0 = that was all, or it is damaged */

/* The decoder is loaded by itself (player_film()). There is room beside it for what Videos has no room for: what is not needed at
 * every moment. */
#ifdef SIM
#define WITH_FILM
#else
#define WITH_FILM __attribute__((noinline, section(".film")))
#endif

#define BLOCK_MOST 512 /* bytes a block can take */
/* videos.c. Between two blocks: sets p and safe for BLOCK_MOST bytes more, zeros at the end of the picture */
void film_more(void);
void film_send(int x, int y, int w, int h);           /* strip, with that part of the picture */

#endif
