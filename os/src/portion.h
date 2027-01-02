/* How much of a recording to write at a time. A card that takes long for it gets less, for a button has to wait for that: but not if less takes just as
 * long, then a recording would only fall behind. For a program that includes this; portion_least = 0 before the first one. */
#ifndef A02_PORTION_H
#define A02_PORTION_H
#include <stdint.h>

static uint32_t portion_least; /* the least time for one piece, in 64ths of a ms. It rises slowly, as a card may become slower */
static int portion_poor;       /* so many times, one after the other, it was much more than that. Once may be chance */

/* n pieces have taken so many ms: how many next time, for no longer than `limit` ms? */
static uint32_t portion(uint32_t n, uint32_t took, uint32_t most, uint32_t limit)
{
	uint32_t each = took * 64 / n + 1;
	if (!portion_least)
		portion_least = each;
	portion_poor = each > portion_least + portion_least / 2 ? portion_poor + 1 : 0;
	portion_least = each < portion_least || n >= most ? each : portion_least + portion_least / 16; /* with the most at once a card is as quick as it can be */
	n = n * limit / (took + 1);
	return portion_poor > 1 || n > most ? most : n ? n : 1;
}

#endif
