#ifndef A02_EQ_H
#define A02_EQ_H
/* What is done to the sound of a song: its tone, and half the rate for those with a very high one */
#include <stdint.h>

/* The numbers are what the settings remember. 0 = as they are, TONE_OWN = what set.bands says */
#define NTONES 12
#define TONE_OWN 11
extern const char tone_name[NTONES][10];
int tone_next(int t, int step); /* the one before (-1) or behind it (1) in the order of the screen */
extern int tone_off;            /* not saved: all songs are as they are, for comparing */

/* Five bands: 60, 230 and 910 Hz, 3.6 and 14 kHz. What a tone does to them, in steps of 1.5 dB from -7 to 7 */
#define TONE_BANDS 5
#define TONE_MOST 7
#define TONE_DB 1.5f
int tone_band(int t, int band);

/* How a tone changes each pitch: its filters */
struct tone_shape {
	float corner[TONE_BANDS]; /* where they work: tan(pi * frequency / rate) */
	float root[TONE_BANDS];   /* the fourth root of their gain. 1 = this one does nothing */
};
extern const float tone_width[TONE_BANDS];
int tone_shape(struct tone_shape *to, int t, uint32_t hz); /* returns the number of bands: the upper ones are too high for a low rate */

/* ..and by how much, as power, one pitch: x = tan(pi * frequency / rate). What everything loses, so that music does not become
 * louder than it was, is not in it. */
static inline float tone_power(const struct tone_shape *to, float x)
{
	float all = 1;
	for (int i = 0; i < TONE_BANDS; i++) {
		float a = to->root[i] * to->root[i], w = tone_width[i], u = x / to->corner[i], p, q;
		u *= u;
		if (i && i < TONE_BANDS - 1) { /* a bell */
			p = (1 - u) * (1 - u);
			q = p + u * (w / a) * (w / a);
			p += u * (w * a) * (w * a);
		} else { /* a shelf, the lower or the upper */
			p = (a - u) * (a - u) + u * a * w * w;
			q = (1 - a * u) * (1 - a * u) + u * a * w * w;
			all *= a * a;
		}
		all *= i < TONE_BANDS - 1 ? p / q : q / p;
	}
	return all;
}

/* Changes n samples of a song in place, the way set.tone says. s begins at a whole word and has room for an even number of them. */
void tone(int16_t *s, int n, uint32_t channels, uint32_t hz);
#define TONE_STACK 10600 /* bytes of it that this needs, with a reserve */
/* Every second sample of n from s, without what is too high for that: how many. */
int halve(int16_t *to, const int16_t *s, int n, uint32_t channels);
void tone_reset(void); /* another song, or another place in it */
uint32_t tone_rate(void); /* of the last sound; 0 = there was none yet */

#endif
