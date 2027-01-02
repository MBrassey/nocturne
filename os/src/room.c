/* Echo and hall, for voice.c. What is heard directly stays as it was; here is what the room adds. It lives on the last half a second, which lies in a line of
 * memory with 12,000 samples a second, so its highest tones are missing, as in every large room. */
#include <string.h>
#include "voice.h"

/* ---------- every other sample ---------- */

/* In 1/32768, and half of it in the middle. Every other sample can have no tone above a quarter of the old rate: of those this lets less than a 20th through at
 * once, and a little higher up none */
static const int16_t halves[VOICE_HALVES] = { 10348, -3131, 1537, -794, 380, -147 };

/* What lies between x[0] and x[apart], as the neighbors have it, in 1/16384. apart: how far these are from each other */
static inline int amid(const int16_t *x, int apart)
{
	int sum = 0;
	for (int j = 0; j < VOICE_HALVES; j++)
		sum += halves[j] * (x[-j * apart] + x[(j + 1) * apart]);
	return sum;
}

void voice_halved(const int16_t *x, int16_t *to, int n)
{
	for (x -= 2 * VOICE_HALVES - 2; n; n--, x += 2)
		*to++ = voice_fits((16384 * x[0] + amid(x - 1, 2)) / 32768);
}

void voice_doubled(int16_t *old, const int16_t *from, int16_t *to, int n)
{
	int16_t all[VOICE_OLD + VOICE_STEP], *x = all + VOICE_HALVES - 1;
	memcpy(all, old, VOICE_OLD * 2);
	memcpy(all + VOICE_OLD, from, (size_t)n * 2);
	memcpy(old, all + n, VOICE_OLD * 2);
	for (; n; n--, x++) {
		*to++ = x[0];
		*to++ = voice_fits(amid(x, 1) / 16384);
	}
}

/* ---------- the line ---------- */

/* In pieces it is a plate of steel that is made to ring (J. Dattorro, Effect Design, 1997): four short ones make a cloud of each sound, and two rows of four
 * keep it, each leading into the other. The echo has the whole line as one */
static const uint16_t size[VOICE_LINES] = { 41, 31, 101, 73, 173, 1103, 449, 929, 227, 1049, 661, 750 };

/* What has waited the longest in piece l. x gets its place */
static float waits(struct room *r, int l, float x)
{
	int16_t *s = r->line + r->from[l] + r->spot[l];
	r->spot[l] = (uint16_t)(r->spot[l] + 1 < size[l] ? r->spot[l] + 1 : 0);
	float d = *s;
	*s = voice_whole(x);
	return d;
}

/* Everything gets through, but spread out. by: the piece is so many samples shorter. That goes to and fro, and so no tone of its own rings in it */
static float spreads(struct room *r, int l, float x, float g, float by)
{
	int a = r->spot[l] + (int)by;
	const int16_t *s = r->line + r->from[l];
	a = a < size[l] ? a : a - size[l];
	float d = s[a];
	d += ((float)s[a + 1 < size[l] ? a + 1 : 0] - d) * (by - (float)(int)by);
	x -= g * d;
	waits(r, l, x);
	return d + g * x;
}

/* What an ear hears of it: the sound of seven places, so many samples ago */
static int16_t ear(const struct room *r, const uint16_t place[7][2])
{
	float y = 0;
	for (int k = 0; k < 7; k++) {
		int l = place[k][0], i = r->spot[l] - 1 - place[k][1];
		float d = r->line[r->from[l] + (i < 0 ? i + size[l] : i)];
		y += k < 3 ? d : -d;
	}
	return voice_whole(.6f * y);
}

/* ---------- the two rooms ---------- */

#define KEEPS .72f /* of what has gone around once */

static void hall(struct room *r, const int16_t *in, int16_t *left, int16_t *right, int n)
{
	static const uint16_t lefts[7][2] = { { 9, 66 }, { 9, 740 }, { 11, 473 }, { 10, 476 }, { 5, 493 }, { 6, 46 }, { 7, 266 } },
		rights[7][2] = { { 5, 88 }, { 5, 898 }, { 7, 667 }, { 6, 306 }, { 9, 526 }, { 10, 83 }, { 11, 29 } };
	float *low = r->low;
	r->turn += .7f / 12000 * (float)n;
	r->turn -= r->turn > 1;
	float by = 3.5f + 3 * voice_sine(r->turn), by2 = 3.5f + 3 * voice_sine(r->turn + .33f);
	for (; n; n--) {
		float x = spreads(r, 1, spreads(r, 0, (float)*in++ * .3f, .75f, 0), .75f, 0);
		x = spreads(r, 3, spreads(r, 2, x, .625f, 0), .625f, 0);
		float a = waits(r, 5, spreads(r, 4, x + KEEPS * low[3], -.7f, by)), b = waits(r, 9, spreads(r, 8, x + KEEPS * low[2], -.7f, by2));
		low[0] += .7f * (a - low[0]); /* high tones are gone first */
		low[1] += .7f * (b - low[1]);
		low[2] = waits(r, 7, spreads(r, 6, KEEPS * low[0], .5f, 0));
		low[3] = waits(r, 11, spreads(r, 10, KEEPS * low[1], .5f, 0));
		*left++ = ear(r, lefts);
		*right++ = ear(r, rights);
	}
}

/* First from the left, then from the right, fainter and duller each time. spot[0]: the oldest sample, of two echoes ago */
static void echo(struct room *r, const int16_t *in, int16_t *left, int16_t *right, int n)
{
	int at = r->spot[0], half = VOICE_LINE / 2;
	for (; n; n--) {
		float once = r->line[at < half ? at + half : at - half], twice = r->line[at];
		r->low[0] += .7f * (once - r->low[0]);
		r->low[1] += .55f * (twice - r->low[1]);
		r->line[at] = voice_whole((float)*in++ * .64f + .36f * r->low[1]); /* never more than it holds */
		*left++ = voice_whole(.773f * r->low[0]);
		*right++ = voice_whole(.534f * r->low[1]);
		at = at + 1 < VOICE_LINE ? at + 1 : 0;
	}
	r->spot[0] = (uint16_t)at;
}

/* ---------- for voice.c ---------- */

void room_begin(struct voice *v)
{
	for (int l = 1; l < VOICE_LINES; l++)
		v->r.from[l] = (uint16_t)(v->r.from[l - 1] + size[l - 1]);
}

/* What the room adds to VOICE_ROOM samples, for both ears */
void room_step(struct voice *v, const int16_t *in)
{
	struct room *r = &v->r;
	int n = v->n / 2;
	int16_t x[VOICE_ROOM / 2], both[2][VOICE_ROOM / 2], y[VOICE_ROOM];
	memcpy(r->in + VOICE_OLDER, in, (size_t)v->n * 2);
	voice_halved(r->in + VOICE_OLDER, x, n);
	memmove(r->in, r->in + v->n, VOICE_OLDER * 2);
	(v->which == VOICE_ECHO ? echo : hall)(r, x, both[0], both[1], n);
	for (int c = 0; c < 2; c++) {
		voice_doubled(r->old[c], both[c], v->half ? y : r->out[c], n);
		if (v->half)
			voice_doubled(r->older[c], y, r->out[c], v->n);
	}
}
