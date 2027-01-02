/* What the player knows of its settings before anything else runs: four registers of the clock, which last while it is off (keep.c
 * has all that is in them).
 *
 * The small program in the boot area reads the chosen colours from them, for the startup picture. It stays on a player while the system
 * gets newer versions. So the check sum and the look keep their places and their meaning, whatever becomes of the other fields. */
#ifndef A02_KEPT_H
#define A02_KEPT_H
#include <stdint.h>

#define NTHEMES     9  /* themes with pictures of their own. The one after them is the listener's (theme.txt) */
#define KEPT_AT(i)  (0xc0030030u + 4 * (uint32_t)(i))
#define KEPT_VER    9  /* changes with what is where, by two each time; at most to 14 */
#define KEPT_NEW    (KEPT_VER + 1) /* the same, but all of it began with the defaults, and is in no file yet: one that is there counts more */
#define CHECK_BITS  9  /* the lowest ones of the first register. Behind them: */
#define LOOK_BITS   7  /* theme * LEVELS + how bright the display is */
#define LEVELS      11

/* FNV-1a, a word at a time */
static inline uint32_t fnv(uint32_t h, const uint32_t *w, uint32_t words)
{
	while (words--)
		h = (h ^ *w++) * 16777619u;
	return h;
}
#define FNV_START 2166136261u

static inline uint32_t kept_check(const uint32_t four[4], uint32_t version)
{
	uint32_t first = four[0] >> CHECK_BITS, h = fnv(fnv(FNV_START ^ version, &first, 1), four + 1, 3);
	return (h ^ h >> CHECK_BITS ^ h >> 2 * CHECK_BITS ^ h >> 3 * CHECK_BITS) & ((1u << CHECK_BITS) - 1);
}

/* The colours to begin with, 0 to NTHEMES - 1. Also 0 if the registers hold nothing that makes sense, as after an empty battery,
 * and if the look is the listener's own, which nobody knows yet. */
static inline uint32_t kept_theme(const uint32_t four[4])
{
	uint32_t theme = (four[0] >> CHECK_BITS & ((1u << LOOK_BITS) - 1)) / LEVELS;
	for (uint32_t version = KEPT_VER; theme < NTHEMES && version < 16; version++)
		if (kept_check(four, version) == (four[0] & ((1u << CHECK_BITS) - 1)))
			return theme;
	return 0;
}

#endif
