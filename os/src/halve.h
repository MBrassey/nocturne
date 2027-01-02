/* Above 64 kHz the rate is halved: then the queue lasts as long as for other songs, and Bluetooth gets a rate it knows. song.hz is that of what
 * comes out, FILE_HZ that of the file. Each decoder that can have such a song brings this along, so the others need no room for it. */
#ifndef A02_HALVE_H
#define A02_HALVE_H
#include <string.h>
#include "codec.h"

static struct {
	float past[2][7]; /* what went into the filters last, and what came out */
	uint32_t second;  /* the next sample completes a pair */
	uint32_t kind;    /* the rate and the channels of what went in; 0 = it was not halved */
} halves __attribute__((section(".data"))); /* part of the file: so there is nothing in it when the decoder has just been loaded */

/* Another place in the song: what was heard last does not go on there */
static void halve_afresh(void)
{
	memset(halves.past, 0, sizeof(halves.past));
	halves.second = 0;
}

/* The song is open, and song.hz as the file says. If it joins another one of its kind, both go through the filters as if they were one */
static void halve_open(void)
{
	uint32_t kind = song.hz > 64000 ? song.hz + song.channels : 0;
	if (!song.follows || halves.kind != kind)
		halve_afresh();
	halves.kind = kind;
	song.halved = kind != 0;
	song.hz >>= song.halved;
}

/* n all-pass filters, one after the other: z holds what was last before, between and behind them. */
static inline __attribute__((always_inline)) float pass(float x, float *z, const float *k, int n)
{
	for (; n--; z++) {
		float y = (x - z[1]) * *k++ + z[0];
		z[0] = x;
		x = y;
	}
	return z[0] = x;
}

/* What becomes of n samples, in place: how many are left. Of each pair the first goes through one chain of all-pass filters, the second through
 * another. In their sum everything up to 21 kHz of 96 is as it was, and what would come out as something else, from 28 kHz on, is 80 dB lower. */
static __attribute__((noinline, optimize("O2"))) uint32_t halve(int16_t *s, uint32_t n)
{
	static const float first[2] = { .22111324f, .6510295f }, second[3] = { .06110633f, .43053378f, .8766859f };
	int16_t *to = s;
	uint32_t m = 0;
	if (!song.halved)
		return n;
	for (; n--; s += song.channels, halves.second ^= 1) {
		for (uint32_t c = 0; c < song.channels; c++) {
			float *z = halves.past[c];
			if (halves.second)
				*to++ = rounded((pass(s[c], z, second, 3) + z[6]) / 2);
			else
				pass(s[c], z + 4, first, 2);
		}
		m += halves.second;
	}
	return m;
}
#endif
