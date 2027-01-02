/* The noise filter of the Recorder with sounds that change as wildly as they can, on the computer and on an emulated Cortex-M4. It has to keep to its
 * memory, and to make the same samples in both places: then what sim/quiet_test.py finds out is true for the player as well. */
#include "../src/quiet.h"
#define WHAT "The noise filter"
#include "sounds.h"

static uint32_t sum;    /* of all samples (FNV) */
static union { struct quiet q; uint32_t all[sizeof(struct quiet) / 4 + 1]; } the APART;

/* So many times 256 samples */
static int keeps_to_it(int rounds)
{
	int16_t x[QUIET_LINES + 2];
	uint32_t room = sizeof(struct quiet) / 4;
	the.all[room] = 0x600df00d;
	x[0] = x[QUIET_LINES + 1] = 0x7ead;
	quiet_open(&the.q);
	for (int i = 0; i < rounds; i++) {
		for (int k = 1; k <= QUIET_LINES; k++)
			x[k] = sound();
		quiet(&the.q, x + 1);
		for (int k = 1; k <= QUIET_LINES; k++)
			sum = (sum ^ (uint16_t)x[k]) * 16777619;
	}
	return the.all[room] == 0x600df00d && x[0] == 0x7ead && x[QUIET_LINES + 1] == 0x7ead;
}

static int still(void)
{
	int16_t x[QUIET_LINES];
	int loud = 0;
	quiet_open(&the.q);
	for (int i = 0; i < 40; i++) {
		memset(x, 0, sizeof(x));
		quiet(&the.q, x);
		for (int k = 0; k < QUIET_LINES; k++)
			loud |= x[k];
	}
	return !loud;
}

__attribute__((noinline)) static void test(void)
{
	const uint32_t want = 0xde1d6155; /* if the filter is changed so that the samples are others, this number is, too */
	check(keeps_to_it(400), "wild sounds");
	check(sum == want, "the same samples as on the other processor");
#ifndef __arm__
	if (sum != want)
		printf("      %#x\n", sum);
	check(keeps_to_it(20000), "wild sounds for a long time");
#endif
	check(still(), "silence stays silent");
}
