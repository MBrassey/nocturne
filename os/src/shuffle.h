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

/* The order of play. A shuffled round starts with the song that was chosen, or was on when shuffle was
 * switched on, and is over when every song had its turn. */
enum { REPEAT_OFF, REPEAT_ALL, REPEAT_ONE, NREPEAT };
struct round { uint32_t seed, n, first, old_seed, old_first, has_old; }; /* n = 0: the next step begins a new round */

/* The song that follows (step 1) or came before (step -1) song `cur` of n, -1 = the round is over.
 * wrap: go on into another round instead. It has an order of its own and ends with `cur`, so no song comes
 * twice in a row; stepping back leads into the round before. */
static inline int32_t round_step(struct round *r, uint32_t new_seed, uint32_t n, uint32_t cur, int step, int wrap)
{
	if (!n)
		return -1;
	if (r->n != n || r->first >= n) {
		r->seed = new_seed;
		r->n = n;
		r->first = cur;
		r->has_old = 0;
	}
	uint32_t to = shuffle_step(r->seed, n, cur, step);
	if (step < 0) {
		if (cur == r->first && r->has_old) {
			r->seed = r->old_seed;
			r->first = r->old_first;
			r->has_old = 0;
			to = shuffle_step(r->seed, n, r->first, -1);
		} else if (cur == r->first) { /* back beyond the start: the round begins there */
			r->first = to;
		}
	} else if (to == r->first) {
		if (!wrap)
			return -1;
		r->old_seed = r->seed;
		r->old_first = r->first;
		r->has_old = 1;
		r->seed = new_seed;
		r->first = to = shuffle_step(new_seed, n, cur, 1);
	}
	return (int32_t)to;
}

/* Both settings in one byte of the settings file. 0 to 3 are what older versions knew: in order,
 * repeat, repeat one, shuffle (without end). They leave alone what they do not know. */
#define NORDERS 6
static inline uint8_t order_pack(int shuffle, int repeat)
{
	return (uint8_t)(!shuffle ? repeat : repeat == REPEAT_ALL ? 3 : repeat == REPEAT_OFF ? 4 : 5);
}
static inline void order_unpack(uint8_t v, int *shuffle, int *repeat)
{
	*shuffle = v >= 3;
	*repeat = v < 3 ? v : v == 3 ? REPEAT_ALL : v == 4 ? REPEAT_OFF : REPEAT_ONE;
}

#endif
