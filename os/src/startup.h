/* The startup picture as it lies in the player's boot area, made by tools/mkart.py (os/art/startup.pic). The small program there shows
 * it first, and then the system once more, pixel by pixel the same: that one has it in os/art/boot.art (style.c).
 *
 * Every part begins with a sector of 512 bytes, so that a program with little room can read one after the other. */
#ifndef A02_STARTUP_H
#define A02_STARTUP_H
#include "kept.h"

#define STARTUP_MAGIC 0x32545241u /* "ART2" */
#define STARTUP_WORDS ((sizeof(struct startup) - 512) / 4)

struct startup {
	uint32_t magic, sum;            /* fnv(FNV_START, .colour, STARTUP_WORDS): of all behind this sector */
	uint32_t none[126];
	uint16_t colour[NTHEMES][256];  /* RGB565, for each theme (kept_theme()) */
	uint8_t px[160][128];           /* numbers of these colours, from the top left */
};
_Static_assert(sizeof(struct startup) == 50 * 512, "whole sectors");

/* These numbers mean the same in every theme, for whoever writes over the picture or instead of it. */
enum { C_BLACK = 0, C_PANEL = 252, C_DIM, C_ACCENT, C_TEXT };

#endif
