#ifndef A02_SHUFFLE_H
#define A02_SHUFFLE_H
#include <stdint.h>

/* A shuffled order of n songs without a list: a keyed 4-round Feistel network on just enough bits,
 * walked until it lands inside 0..n-1. It is one-to-one, so every song comes once before any comes
 * again, and stepping back retraces the way. */
static inline uint32_t shuffle_round(uint32_t seed, int r, uint32_t v)
{
	v = (v + 1) * 0x9e3779b1u ^ seed ^ (uint32_t)r * 0x85ebca6bu;
	v = (v ^ v >> 15) * 0x2c1b3c6du;
	return v ^ v >> 13;
}

/* back = 0: the song at place i; back = 1: the place of song i */
static inline uint32_t shuffle_map(uint32_t seed, uint32_t n, uint32_t i, int back)
{
	int half = 1;
	while (half < 16 && (1u << 2 * half) < n)
		half++;
	uint32_t mask = (1u << half) - 1;
	do {
		uint32_t l = i >> half, r = i & mask;
		for (int k = 0; k < 4; k++) {
			uint32_t t = back ? l : r;
			t = (shuffle_round(seed, back ? 3 - k : k, t) & mask) ^ (back ? r : l);
			if (back) {
				r = l;
				l = t;
			} else {
				l = r;
				r = t;
			}
		}
		i = l << half | r;
	} while (i >= n);
	return i;
}

/* the song after (step 1) or before (step -1) song `cur` */
static inline uint32_t shuffle_step(uint32_t seed, uint32_t n, uint32_t cur, int step)
{
	if (n < 2 || cur >= n)
		return 0;
	uint32_t at = shuffle_map(seed, n, cur, 1);
	at = step > 0 ? (at + 1 == n ? 0 : at + 1) : (at ? at - 1 : n - 1);
	return shuffle_map(seed, n, at, 0);
}

#endif
