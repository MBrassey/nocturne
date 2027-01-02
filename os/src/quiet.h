/* Takes the noise out of a recording and leaves the voices: what hums, hisses or roars all the time becomes quiet. Nothing of the player is
 * needed for it, only memory. See docs/dev/quiet.md. */
#ifndef A02_QUIET_H
#define A02_QUIET_H
#include <stdint.h>
#define QUIET_LINES 256         /* so many samples at a time, and what comes back is as many late */
#define QUIET_BANDS 256
struct quiet {
	float work[2 * QUIET_LINES];
	float calm[QUIET_BANDS];    /* 1 / the power of the noise in each band */
	float voice[QUIET_BANDS];   /* what was left of each band the last time, as a power */
	float sine[3 * QUIET_LINES / 2]; /* three quarters of it */
	int16_t before[QUIET_LINES], tail[QUIET_LINES]; /* what came the last time; what is to be added the next time */
	uint8_t sure[QUIET_BANDS];  /* how long there has been a voice, 255 = all the time */
	uint32_t turns;
};
void quiet_open(struct quiet *);
void quiet(struct quiet *, int16_t *x); /* QUIET_LINES of them, 24,000 in a second; the result in their place */
#endif
