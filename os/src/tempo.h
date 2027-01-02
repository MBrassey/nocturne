/* Faster or slower at the same pitch: what the decoder delivers comes through here on its way to the sound queue (player.c) */
#ifndef A02_TEMPO_H
#define A02_TEMPO_H
#include <stdint.h>
#include "codec.h"

/* Forgets what was before. Has room for two pieces from now on: the last samples of the song, and behind them the new ones. */
void tempo_begin(int16_t *room);
/* So many new ones are there, stereo. It takes no more before tempo_piece() returns 0. */
void tempo_feed(int n, uint32_t hz);
/* The next piece at this speed (player.h): how many samples, at most PIECE. 0 = that takes more of them; over: there are no
 * more, this is the rest. */
int tempo_piece(int16_t *to, int speed, int over);

#endif
