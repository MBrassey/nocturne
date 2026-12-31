/* What a folder looks like: between covers.c, which is always there, and the parts that take turns in memory while covers are
 * looked for and made:
 *
 *   coverfind.c  decides what is to be done next. Goes through a folder, finds the picture in it or in a song, and learns
 *                what a JPEG has.
 *   coverfilm.c  finds one in a film, and tells how long that is.
 *   coverjpeg.c  makes the cover from JPEG,
 *   covermore.c  from BMP,
 *   coverpng.c   and from PNG.
 *   coverkeep.c  writes it into the file of covers.
 *   coverbook.c  has nothing to do with them. It works in the same way, below a short list of books.
 *
 * One of them is loaded at a time (load.h), to where the wallpaper is: art_wall. Meanwhile style.c draws that from the firmware image;
 * the next screen without covers brings it back (main.c). What lies where in these 10.5 KB (link.ld):
 *
 *   the part in memory               up to __cover_most bytes, read by load() with nothing else touched
 *   its own variables                behind it. They hold anything when it is loaded
 *   struct art and what jpeg.h has   at the end: what the parts hand to each other. They stay until the wallpaper or a program
 *                                    is loaded; then cover_part is 0, and all begins anew.
 *
 * Besides, they borrow memory that belongs to others, who take it back without asking. So before each step a part looks whether what it
 * left there is still its own, and otherwise reads or makes it again:
 *
 *   the drawing buffer (gfx.h)       between two drawings: pieces of the file, and tables of a JPEG (coverget.h)
 *   the free end of the names        of the list on show (lists_spare() in library.c), as long as it stays: the cover of a folder that is
 *                                    not in sight, or the rows of a large one
 *   the memory of the sound          only for PNG and only while nothing sounds: what was unpacked last, 32 KB (coverpng.c) */
#ifndef A02_COVERART_H
#define A02_COVERART_H
#include <stdint.h>
#include "covers.h"
#include "ff.h"

/* Sixteen pixels, 4 each way: two colours, and for each pixel 3 bits for how much of the second one it has (cover_mix[], of 16),
 * the first pixel in the lowest ones. */
struct block { uint16_t a, b; uint8_t mix[6]; };
#define SMALL 48                                          /* pixels, each way */
#define SMALL_BLOCKS (SMALL / 4 * SMALL / 4)
#define SMALL_BYTES (SMALL_BLOCKS * sizeof(struct block))
static inline uint32_t cover_mix(uint32_t m) { return (m * 147 + 28) >> 6; } /* 0 2 5 7 9 11 14 16 */
extern struct block cover_blocks[CSLOTS * SMALL_BLOCKS];  /* each of the tiles in sight; or a large one, which has them all */

/* ---------- what covers.c and the parts both know ---------- */

struct slot {
	uint32_t key, sum;       /* whose picture it is (cover_key()), and what it was made from: */
	uint16_t nth;            /* which of the pictures that come into question, and a sum of all up to that one (coverfind.c) */
	int16_t entry;           /* of the list on show, + 1 */
	uint8_t is, sure;        /* what it has, as far as is known; the folder has been looked at */
	uint8_t save;            /* it is to be kept in the file; or can only be made when nothing sounds; or the storage has failed: it is looked for
	                          * again when it comes into sight once more */
};
enum { COVER_READING, COVER_NONE, COVER_THERE }; /* is */
enum { SAVE = 1, WHEN_QUIET, AGAIN };             /* save */
extern struct covers {
	struct slot slot[CSLOTS];/* the tiles in sight */
	uint32_t list;           /* which list that is, * 128 + size */
	uint8_t job;             /* the one that is worked at, + 1; CSLOTS + 1: a folder that is not in sight. 0 = none, or not any more */
	uint8_t size;            /* of the pictures, in pixels each way: 48, or a single one with 72 or 96 */
	uint8_t looked;          /* for the file of covers: */
	uint8_t open;            /* it is there; 2: it is being made; */
	uint8_t locked;          /* writing it has failed: not again until a storage is started anew */
	FIL file;
} covers;

enum { GO, FIND, JPEG, MORE, KEEP, PNG, BOOK, FILM, COVER_PARTS = FILM, IDLE, DRAW }; /* what a part gives: it goes on; this part is to go on; there is nothing
                                                                       * to do now; DRAW + i: the tile of entry i is to be drawn again */
struct cover_part {
	uint32_t magic;
	int (*work)(int top);    /* a few ms of it. The tiles from entry `top` on are in sight; or it is COVER_SONG or one of those behind it.
	                          * Below 0, only for BOOK: the list with ~top is being drawn */
};
#define COVER_MAGIC 0x31564f43u
#ifdef SIM
#define COVER_HEAD(name) const struct cover_part name
extern const struct cover_part cover_find, cover_jpeg, cover_more, cover_keep, cover_png, cover_book, cover_film;
#else
#define COVER_HEAD(name) const struct cover_part __attribute__((used, section(".app_head"))) name
#endif

/* ---------- the file of covers ---------- */

/* Its size never changes: first a sector for each of SETS groups of folders, with notes of the 32 pictures that were made last, the
 * newest first; then the pictures. Each has a sum. So whatever is written over it, or cut off in the middle, or comes from
 * somewhere else, is only looked for once more; and as nothing of the file grows, the card's own tables are never touched. */
#define COVER_FILE "/A02OS.PIC"
#define SETS 64
#define WAYS 32
struct note {
	uint32_t key, sum;
	uint16_t nth;
	uint8_t way, there;      /* where the picture is; 0 = there is none */
	uint32_t check;
};
struct picture { struct note note; struct block block[SMALL_BLOCKS]; uint8_t free[80]; };
_Static_assert(sizeof(struct picture) == 1536, "whole sectors");
#define COVER_FILE_SIZE (SETS * 512u + SETS * WAYS * sizeof(struct picture))
#define NOTES_AT(key) ((key) % SETS * 512)
#define PICTURE_AT(key, way) (SETS * 512 + ((key) % SETS * WAYS + (way)) * sizeof(struct picture))
#define QUARTER(key, q) ((key) + (uint32_t)(q) * 0x9e3779b1u) /* one of 96x96 lies there in four pieces */

/* covers.c */
uint32_t cover_key(int i);                                    /* of entry i, as it is looked at now, at this size */
uint32_t cover_check(const void *p, uint32_t bytes, uint32_t sum);
const struct note *cover_note(uint32_t key);                  /* what the file says of it; in the drawing buffer. 0 = nothing */

#endif
