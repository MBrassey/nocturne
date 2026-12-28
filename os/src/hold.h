#ifndef A02_HOLD_H
#define A02_HOLD_H
#include <stdint.h>

/* A button hold on the 32-bit cycle counter; the time asked for must be under its 44 s wrap. */
struct hold { uint32_t since, seen, off; };
#define HOLD_BLIP 3 /* this many readings in a row may be wrong without ending a hold */

/* 1 once `down` has been true for `cycles` and in many readings, blips apart; never on the first */
static inline int held_for(struct hold *h, int down, uint32_t now, uint32_t cycles)
{
	if (!down) {
		if (++h->off > HOLD_BLIP)
			h->seen = 0;
		return 0;
	}
	h->off = 0;
	if (!h->seen++)
		h->since = now;
	return h->seen > 100 && now - h->since >= cycles;
}

#endif
