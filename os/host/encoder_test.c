/* The encoder of recordings with sounds that change as wildly as they can, on the computer and on an emulated Cortex-M4. It has to keep to its
 * memory and to frames of one length, and to make the same bytes in both places: then what sim/encoder_test.py finds out with two decoders is
 * true for the player as well. */
#include "../src/mp3enc.h"
#define WHAT "The encoder"
#include "sounds.h"

static uint32_t sum;    /* of all bytes (FNV) */
static union { struct enc e; uint32_t all[ENC_BYTES(2) / 4 + 2]; } the APART;

/* So many times 576 samples, now and then with a pause in between */
static int keeps_to_it(int hz, int channels, int kbps, int rounds)
{
	static int16_t in[2 * ENC_LINES];
	struct enc *e = &the.e;
	uint32_t room = ENC_BYTES(channels) / 4;
	int made = 0, given = 0, length = kbps * 3;
	the.all[room] = 0x600df00d;
	if (!enc_open(e, hz, channels, kbps) || e->frame != length)
		return 0;
	for (int i = 0; i < rounds; i++) {
		for (int k = 0; k < ENC_LINES * channels; k++)
			in[k] = sound();
		int n = enc_add(e, any(20) ? in : 0);
		given++;
		if (given % e->granules == 0 && !any(50))
			n = enc_rest(e); /* all there is, with what was ready before */
		if (n % length || n < 0 || n > ENC_OUT)
			return 0;
		for (int k = 0; k < n; k++)
			sum = (sum ^ e->out[k]) * 16777619;
		if (n && (e->out[0] != 0xff || (e->out[1] & 0xe0) != 0xe0))
			return 0;
		enc_taken(e, n);
		made += n / length;
		if (given / e->granules - made > 5 || made > given / e->granules)
			return 0;
	}
	return the.all[room] == 0x600df00d;
}

__attribute__((noinline)) static void test(void)
{
	static const struct { int hz, channels, kbps; const char *name; } how[] = { { 24000, 1, 48, "a memo, Small" }, { 24000, 1, 96, "Good" }, { 48000, 2, 128, "the radio, Small" },
		{ 48000, 2, 192, "Good" }, { 48000, 2, 224, "Best" }, { 24000, 1, 32, "the least" } };
	const uint32_t want = 0x54b670c5; /* if the encoder is changed so that the bytes are others, this number is, too */
	for (int k = 0; k < 6; k++)
		check(keeps_to_it(how[k].hz, how[k].channels, how[k].kbps, 150), how[k].name);
	check(sum == want, "the same bytes as on the other processor");
#ifndef __arm__
	if (sum != want)
		printf("      %#x\n", sum);
	for (int k = 0; k < 6; k++)
		check(keeps_to_it(how[k].hz, how[k].channels, how[k].kbps, 4000), how[k].name);
#endif
}
