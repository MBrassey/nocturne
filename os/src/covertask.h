/* What the parts for covers (coverart.h) hand to each other. */
#include <string.h>
#include "coverart.h"
#include "library.h"
#include "gfx.h"
#include "hw.h"
#include "lcd.h"
#include "player.h"
#include "bits.h"
#include "codec.h"
#include "radio.h"
#include "chime.h"

#ifndef OWNER /* coverfind.c has these variables */
#define SHARED extern
#elif defined(SIM)
#define SHARED __attribute__((section("vars_covers"), aligned(8)))
#else
#define SHARED __attribute__((section(".cover_vars")))
#endif

/* Some songs do not have their picture as it was: programs may have put a zero behind each 0xff (ID3), and Ogg has it in letters,
 * four for three bytes, with the head of a new page wherever one is full. So the way to a byte leads over all before it. Places on
 * the way are remembered, for going back. */
enum { PLAIN, ZEROS = 1, PAGES = 2, LETTERS = 4 };
struct stop { uint32_t at, pos, left; }; /* so many bytes further on in the picture (or among the letters): there in the file, and
                                          * so many are left of the page */
#define SPREAD 7              /* evenly, */
#define STOPS (5 + SPREAD)    /* and where each of those that read has got to */

SHARED struct art {
	uint8_t failed;           /* the storage did not answer */
	uint8_t begin;            /* the part that is loaded next has done nothing for this yet */
	uint8_t stage, tries;     /* how far coverfind.c is; so many pictures were no good; */
	uint8_t known;            /* one is remembered: is it still the right one? */
	uint8_t turned;           /* how the camera was held: 4 = rows become columns, then 1 = right to left, 2 = upside down */
	uint8_t pieces;           /* so many are in LENT->data */
	uint8_t looked;           /* for the places of films, as long as this list is on show */
	uint32_t piece[4];        /* the number of each of those pieces in the file, + 1 */
	FIL file;                 /* with the picture.. */
	struct source {
		uint32_t base, size;  /* ..here. If it is not plain, this is what holds it, and it begins */
		uint32_t skip, begin; /* so many letters and bytes further on. If it is plain, so many bytes of it are not in the file, but
		                       * in film_tables() */
		uint8_t how;
	} is;
	uint16_t nth, from;       /* which one this is, and the first that has not been tried; */
	uint32_t sum;             /* of all up to this */
	struct stop stop[STOPS];
	uint32_t list;            /* the list on show; if this is not right, nothing here is */
	int16_t first, done;      /* of its folders, so many from this one on have been seen to */
	struct slot unseen;       /* one that is not in sight: its cover is only made for the file */
	uint16_t count[2];        /* of the songs in the folder, and of the folders */
} art;
enum { START, PATH, WALK, ON, LOOK, HEAD, SKIP, MADE, LOST, WAITS }; /* art.stage */


/* Then the memory of the decoders and of the sound output is free (codec_mem, shared_buf, more_buf). */
static inline int nothing_sounds(void) { return !song_file.obj.fs && radio_state == RADIO_OFF && chime_n < 0; }

/* What is worked at, and where its picture goes. Nobody else needs that memory while the same list is on show. */
static inline struct slot *task(void) { return covers.job <= CSLOTS ? &covers.slot[covers.job - 1] : &art.unseen; }
static inline struct block *place(void)
{
	return covers.job <= CSLOTS ? &cover_blocks[(covers.job - 1) * SMALL_BLOCKS] : lists_spare(SMALL_BYTES);
}
#define LARGE_ROWS (8 * 2 * SMALL * 4)     /* bytes, for the rows of a large one (coverdraw.h).. */
static inline uint8_t *film_tables(void) { return lists_spare(LARGE_ROWS + 600); } /* ..and before them this */

