/* A good moment to write a file beside a song. Some cards need a fifth of a second for a write now and then. A song has that much in memory
 * only when it has just read on, which it does some twenty times a second. */
#ifndef A02_FED_H
#define A02_FED_H
#include "app.h" /* np_paused */
#include "codec.h"
#include "player.h"

static inline int well_fed(void)
{
	player_fill();
	return np_paused || !player_needs() || song.fill > INBUF - 600;
}

/* Waits for one, but not for ever. */
static inline void feed_well(void)
{
	for (int i = 0; i < 100 && !well_fed(); i++)
		delay(1);
}

#endif
