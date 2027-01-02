/* The voices of a recording with sounds that change as wildly as they can, on the computer and on an emulated Cortex-M4. They have to keep to their memory,
 * to make the same samples in both places (then what sim/voice_test.py finds out is true for the player as well), and to stay within their time. */
#include "../src/voice.h"
#define WHAT "The voices"
#include "sounds.h"

static uint32_t sum;    /* of all samples (FNV) */
static union { struct voice v; uint32_t all[sizeof(struct voice) / 4 + 1]; } the APART;
static const uint32_t rate[] = { 24000, 48000, 44100, 22050, 16000, 11025, 8000 };

/* So many samples in pieces of any length, with another voice now and then */
static int keeps_to_it(int which, uint32_t hz, int samples)
{
	int16_t x[2 * 300 + 2];
	uint32_t room = sizeof(struct voice) / 4;
	memset(&the, 0xa5, sizeof(the));
	the.all[room] = 0x600df00d;
	voice_open(&the.v, hz);
	voice_choose(&the.v, which);
	while (samples > 0) {
		int n = 1 + (int)any(300);
		x[0] = x[2 * n + 1] = 0x7ead;
		for (int k = 1; k <= 2 * n; k++)
			x[k] = sound();
		voice_piece(&the.v, x + 1, n);
		for (int k = 1; k <= 2 * n; k++)
			sum = (sum ^ (uint16_t)x[k]) * 16777619;
		if (the.all[room] != 0x600df00d || x[0] != 0x7ead || x[2 * n + 1] != 0x7ead)
			return 0;
		if (!any(60))
			voice_choose(&the.v, (int)any(VOICES));
		samples -= n;
	}
	return 1;
}

static int still(int which)
{
	int16_t x[2 * 480];
	int loud = 0;
	voice_open(&the.v, 24000);
	voice_choose(&the.v, which);
	for (int i = 0; i < 30; i++) {
		memset(x, 0, sizeof(x));
		voice_piece(&the.v, x, 480);
		for (int k = 0; k < 2 * 480; k++)
			loud |= x[k];
	}
	return !loud;
}

/* What does not change comes back as it was, but for the first 5 ms */
static int as_it_was(void)
{
	int16_t x[600], y[600];
	int same = 1;
	voice_open(&the.v, 48000);
	for (int i = 0; i < 20; i++) {
		for (int k = 0; k < 600; k++)
			y[k] = x[k] = sound();
		voice_piece(&the.v, y, 300);
		same &= !i || !memcmp(x, y, sizeof(x));
	}
	return same;
}

__attribute__((noinline)) static void test(void)
{
	const uint32_t want = 0xd029570a; /* if a voice is changed so that the samples are others, this number is, too */
	int all = 1;
	for (int i = 0; i < 7; i++)
		for (int w = 0; w < VOICES; w++)
			all &= keeps_to_it(w, rate[i], 6000);
	check(all, "wild sounds in every voice, at every rate");
	check(sum == want, "the same samples as on the other processor");
#ifndef __arm__
	if (sum != want)
		printf("      %#x\n", sum);
	for (int w = 0; w < VOICES; w++)
		all &= keeps_to_it(w, rate[any(7)], 3000000);
	check(all, "wild sounds for a long time");
#endif
	all = 1;
	for (int w = 0; w < VOICES; w++)
		all &= still(w);
	check(all, "silence stays silent");
	check(as_it_was(), "as it was: not a sample is changed");
}
