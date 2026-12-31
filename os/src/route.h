/* Where the sound may go: headphones or speaker (pure logic; host/route_test.c). Fed with samples of the ladder
 * (PMU+0x64), one a millisecond, or every ten or so during other work.
 *  - The jack has changed once it has looked different for ROUTE_MS and in ROUTE_SAMPLES samples in a row. That is
 *    reported as an event, and disarms the speaker. Only route_arm() arms it, for a Play of the user with nothing in
 *    the jack.
 *  - The buttons share the ladder. While one is held nothing is known about the jack, so nothing changes: the speaker
 *    goes on if it was on, and stays off if it was off. */
#ifndef A02_ROUTE_H
#define A02_ROUTE_H
#include <stdint.h>

#define ROUTE_JACK_THR 784 /* below: headphones, as in the original system */
#define ROUTE_PHONES_MIN 640 /* above the highest key level (Back ~559) */
#define ROUTE_MS 40
#define ROUTE_SAMPLES 8

enum { JACK_UNKNOWN, JACK_EMPTY, JACK_PHONES };
enum { RC_EMPTY, RC_PHONES, RC_OTHER };
enum { ROUTE_EV_NONE, ROUTE_EV_INSERTED, ROUTE_EV_REMOVED };

struct route {
	uint8_t jack;   /* what is in it: JACK_* */
	uint8_t cls;    /* what the last samples say: RC_* */
	uint8_t firm;   /* they are enough to go by */
	uint8_t armed;  /* the user wants the speaker */
	uint16_t run;   /* how many they are, and since when */
	uint32_t since;
};

static inline void route_reset(struct route *r) { *r = (struct route){ .jack = JACK_UNKNOWN, .cls = RC_OTHER }; }
int route_sample(struct route *r, uint32_t raw, uint32_t ms); /* returns ROUTE_EV_* */
int route_gate(const struct route *r);           /* 1 = speaker amp may be on */
int route_arm(struct route *r);                  /* 1 if armed: nothing in the jack now, or armed before and no change since */
int route_audible(const struct route *r);        /* 1 = headphones are in, or the speaker may be on */

#endif
