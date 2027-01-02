/* The encoder of recordings without the rest of the system (encoder_test.py):
 *   encoder IN OUT.mp3 HZ CHANNELS KBPS [EVERY]     IN: samples of 16 bits. EVERY: a pause after so many, as recorder.c makes it */
#include "mp3enc.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static FILE *out;
static struct enc *e;
static uint32_t bytes, base, frames;

static void give(int n)
{
	bytes += (uint32_t)fwrite(e->out, 1, (size_t)n, out);
	enc_taken(e, n);
}

/* All that has been heard gets into whole frames */
static void rest(int channels)
{
	if (channels == 2 && e->second)
		give(enc_add(e, 0));
	for (int k = 0; k < 2 * channels; k++)
		give(enc_add(e, 0));
	give(enc_rest(e));
	frames += (bytes - base) / (uint32_t)e->frame;
	base = bytes;
}

int main(int argc, char **argv)
{
	if (argc < 6)
		return 2;
	int channels = atoi(argv[4]);
	long every = argc > 6 ? atol(argv[6]) : 0;
	FILE *in = fopen(argv[1], "rb");
	out = fopen(argv[2], "wb");
	e = malloc(ENC_BYTES(channels)); /* exactly, so that it shows if it needs more */
	if (!in || !out || !enc_open(e, atoi(argv[3]), channels, atoi(argv[5])))
		return 2;
	uint8_t *first = malloc((size_t)e->frame);
	int16_t *pcm = malloc((size_t)channels * ENC_LINES * 2);
	base = (uint32_t)fwrite(first, 1, (size_t)enc_info(e, first, 0, 0), out);
	bytes = base;
	int pauses = 0;
	for (long n = 0;;) {
		size_t want = every && every - n < ENC_LINES ? (size_t)(every - n) : ENC_LINES, got = fread(pcm, 2 * (size_t)channels, want, in);
		memset(pcm + got * (size_t)channels, 0, (ENC_LINES - got) * (size_t)channels * 2);
		if (got)
			give(enc_add(e, pcm));
		n += (long)got;
		if (got == want && n != every)
			continue;
		rest(channels);
		if (got < want)
			break;
		n = 0;
		for (int k = 0; channels == 1 && k < 34; k++, pauses = 1, frames++) {
			static const uint8_t quiet[480] = { 0xff, 0xf3, 0xe4, 0xc4 };
			bytes += (uint32_t)fwrite(quiet, 1, sizeof(quiet), out);
			base = bytes;
		}
	}
	enc_info(e, first, frames, bytes);
	if (pauses)
		memcpy(first + e->head, "Xing", 4);
	rewind(out);
	fwrite(first, 1, (size_t)e->frame, out);
	free(first);
	free(pcm);
	free(e);
	fclose(in);
	return fclose(out) ? 2 : 0;
}
