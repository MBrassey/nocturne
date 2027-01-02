/* What makes the cover of an EPUB (bookcover.c), for the shelf of Books: a code of its own in the decoders' place, "NOCBCOVRCOD". It works only while
 * nothing is to be heard, and anybody who plays something takes its place without asking: so quiet() and maker() come before each call. */
#ifndef A02_BOOKCOVER_H
#define A02_BOOKCOVER_H
#include <stdint.h>
#include "air.h"
#include "alarm.h"
#include "chime.h"
#include "codec.h"
#include "tapes.h"

struct bookcover {
	uint32_t magic;       /* COVER_MAKER */
	/* book: the path of the EPUB. The draft belongs to the caller, open and empty: whoever closes it and deletes it may leave the work at any time.
	 * 0 = the storage did not answer */
	int (*begin)(const char *book, FIL *draft);
	/* Some thousandths of a second of the work: 1 = the cover is ready, or the book has none, and the draft is not needed any more; 0 = there is more
	 * to do; -1 = a storage did not answer, or there is no room on it */
	int (*on)(void);
	/* Then it is written down, in what is made of this book (epub.h): that has its text, or is not there yet. It lies beside the book, or `away` in the
	 * other storage. The draft goes before that: so none stays behind if the power does, for it is made once more. 0 = that failed */
	int (*put)(const char *book, int away);
};
#define COVER_MAKER 0x31564342u
#ifdef SIM
#define BOOKCOVER_HEAD const struct bookcover
#else
#define BOOKCOVER_HEAD const struct bookcover __attribute__((used, section(".app_head")))
#endif
extern const struct bookcover bookcover;

/* It is still there */
static inline int maker(void) { return *(const volatile uint32_t *)(const void *)codec_place == COVER_MAKER; }
static inline int quiet(void) { return !playing && !tape_on && !on_air && chime_n < 0; }
#endif
