/* The instrument behind Pulse: see synth.h. How it sounds and what it costs is told in docs/dev/pulse.md.
 *
 * Everything is made in blocks of 32 samples, 0.7 ms. A corner that passes the top begins its note at the very sample, somewhere in a block. The
 * notes of a shape go into two channels of its own, one more to the left and one more to the right; from there some of it goes into an echo that keeps
 * the time of the bar, and into a small hall. These two work with half the rate. At the end come the filter that tilting the player moves, and a
 * limiter that rounds what would be too loud instead of cutting it off.
 *
 * Waves come from tables that have no harmonics above what the rate can carry: one for each octave. So nothing is heard that was not meant.
 *
 * All that runs for each sample is in whole numbers, as the processor multiplies two of 32 bits in one step and adds the upper half to a third (high(),
 * more_top()). 1 is 1 << 24 in the channels of the notes, 1 << 23 where the shapes come together, and 1 << 18 on the way into and out of the hall. */
#include <string.h>
#include "synth.h"
#include "codec.h"
#include "player.h"
#include "hw.h"

#define HZ       ((float)SYNTH_HZ)
#define BLOCK    32
#define HALF     (BLOCK / 2)
#define NOTES    16
#define STRINGS  5
#define LONGEST  716 /* samples of the deepest string: 62 Hz */
#define SECONDS(t) (HZ / BLOCK * (t))
#define APART    __attribute__((noinline)) /* the compiler would put copies of it everywhere */

struct synth synth;
static struct pattern now;

/* ---------- numbers ---------- */

static inline float root(float x)
{
#ifndef SIM
	__asm__("vsqrt.f32 %0, %0" : "+t"(x));
	return x;
#else
	return __builtin_sqrtf(x);
#endif
}

/* 2 to the power of x, good to 1/10000 */
static APART float power(float x)
{
	x += 127;
	int whole = (int)x;
	float f = x - (float)whole;
	union { uint32_t u; float f; } v = { (uint32_t)whole << 23 };
	return v.f * (1 + f * (0.695776f + f * (0.224494f + f * 0.079727f)));
}

/* so much is left after one block of what falls to a third in t seconds */
static APART float falls(float t) { return power(-1.442695f / SECONDS(t)); }

static inline int chance(void) /* 32 bits */
{
	return (int)(synth.noise = synth.noise * 1664525u + 1013904223u);
}

/* What the processor does in one step, and the compiler would do in several: the upper half of a product of 32 x 32 bits, cut off or rounded; the
 * same added to a sum; a sum and a product of 32 x 16 bits without its lowest 16, where these are the upper or the lower half of b; and a sum and a
 * product of the two lower halves */
#ifndef SIM
static inline int high(int a, int b) { int r; __asm__("smmul %0, %1, %2" : "=r"(r) : "r"(a), "r"(b)); return r; }
static inline int high_round(int a, int b) { int r; __asm__("smmulr %0, %1, %2" : "=r"(r) : "r"(a), "r"(b)); return r; }
static inline int more_high(int sum, int a, int b) { __asm__("smmla %0, %1, %2, %0" : "+r"(sum) : "r"(a), "r"(b)); return sum; }
static inline int more_top(int sum, int a, int b) { __asm__("smlawt %0, %1, %2, %0" : "+r"(sum) : "r"(a), "r"(b)); return sum; }
static inline int more_low(int sum, int a, int b) { __asm__("smlawb %0, %1, %2, %0" : "+r"(sum) : "r"(a), "r"(b)); return sum; }
static inline int more_part(int sum, int a, int b) { __asm__("smlabb %0, %1, %2, %0" : "+r"(sum) : "r"(a), "r"(b)); return sum; }
#else
static inline int high(int a, int b) { return (int)((int64_t)a * b >> 32); }
static inline int high_round(int a, int b) { return (int)(((int64_t)a * b + 0x80000000LL) >> 32); }
static inline int more_high(int sum, int a, int b) { return (int)(((int64_t)sum * (1LL << 32) + (int64_t)a * b) >> 32); }
static inline int more_top(int sum, int a, int b) { return sum + (int)((int64_t)a * (int16_t)(b >> 16) >> 16); }
static inline int more_low(int sum, int a, int b) { return sum + (int)((int64_t)a * (int16_t)b >> 16); }
static inline int more_part(int sum, int a, int b) { return sum + (int16_t)a * (int16_t)b; }
#endif

static inline int within(int v, int bits) /* as a number with a sign that has so many bits */
{
#ifndef SIM
	__asm__("ssat %0, %1, %0" : "+r"(v) : "I"(bits));
	return v;
#else
	int most = (1 << (bits - 1)) - 1;
	return v > most ? most : v < -most - 1 ? -most - 1 : v;
#endif
}

/* ---------- waves ---------- */

/* A table has in each word a number, in the upper half, and twice how much the next one is more. So it goes up to half of what 32 bits hold: 1 << 30. */
#define SINE_BITS 9
static uint32_t sine[1 << SINE_BITS];
/* A sawtooth for each octave from 86 Hz on: as many samples, as a power of two */
static const uint8_t saw_bits[] = { 9, 9, 8, 8, 7, 7, 6 };
#define OCTAVES 7
#define SAW_LOW 86.0f
static uint32_t *saws; /* SYNTH_ROOM of them, somebody else's memory */
_Static_assert(SYNTH_ROOM == 512 + 512 + 256 + 256 + 128 + 128 + 64, "saws");

/* The wave at this place, between two samples of its table. What stands in the lower half is less than one step of 16 bits */
static inline int look(const uint32_t *t, uint32_t at, int bits)
{
	int w = (int)t[at >> (32 - bits)];
	return more_part(w, w, (int)(at << bits >> 17));
}

static uint32_t pair_of(float a, float b)
{
	int from = (int)(a + (a < 0 ? -.5f : .5f)), to = (int)(b + (b < 0 ? -.5f : .5f));
	return (uint32_t)from << 16 | (uint16_t)(2 * (to - from));
}

static float sine_of(int i) /* i: 1024 are a turn */
{
	int q = i & 255, part = i >> 8 & 3;
	float x = (float)(part & 1 ? 256 - q : q) * (1.5707963f / 256), y = x * x;
	y = x * (1 - y / 6 * (1 - y / 20 * (1 - y / 42 * (1 - y / 72))));
	return part & 2 ? -y : y;
}

static void tables(void)
{
	for (int i = 0; i < 1 << SINE_BITS; i++)
		sine[i] = pair_of(sine_of(2 * i) * 16383, sine_of(2 * i + 2) * 16383);
	uint32_t *to = saws;
	float *sum = (float *)(void *)codec_more; /* nothing else is there yet */
	for (int o = 0; o < OCTAVES; o++) {
		int n = 1 << saw_bits[o], most = o ? 220 >> o : 110, each = 1024 / n;
		memset(sum, 0, (size_t)n * sizeof(*sum));
		for (int h = 1; h <= most; h++) {
			float x = (float)h / (float)(most + 1), a = (1 - x * x) * (1 - x * x) / (float)h * (1 / 1.75f); /* the highest fade out: no ringing */
			for (int i = 0, at = 0; i < n; i++, at += h * each)
				sum[i] += a * (float)((int)sine[at >> 1 & 511] >> 16);
			if (!(h & 15))
				wdt_feed();
		}
		for (int i = 0; i < n; i++)
			to[i] = pair_of(sum[i], sum[(i + 1) & (n - 1)]);
		to += n;
	}
}

/* ---------- the voices ---------- */

enum { SAW, FM, NOISE, STRING };
struct layer {
	uint8_t kind;
	float loud, rise, fall;    /* seconds */
	/* SAW: how far two of them are apart, in parts of the pitch; the filter: from.. to so many Hz more at the beginning, falling so fast; how sharp
	 * NOISE: the same filter; a = what of it is heard: 0 = what is above, 1 = what lies around it
	 * FM: two pairs, each with one wave that bends the other: their pitches; how much it bends at first, and how fast that falls;
	 *     of the second pair how loud it is and how fast it falls. bend, bends: the pitch at the beginning, times so much more, and how fast that ends
	 * STRING: how dull it is, how long it sounds */
	float a, b, c, d, e, f, g, h, i, bend, bends;
};
struct voice {
	uint8_t layers, chord, most; /* chord: three notes at once; most: so many may sound together */
	uint8_t low;                 /* the key of its lowest octave */
	float wide, wet;             /* how far to the sides, and how much of what is asked for goes into the hall */
	struct layer layer[2];
};

static const struct voice voices[VOICES] = {
	[V_KICK] = { 2, 0, 2, 28, 0, .25f, {
		{ FM, .738f, 0, .15f, 1, 1, .55f, .05f, 2, 1, .0f, .1f, .0f, 5.2f, .017f },
		{ NOISE, .119f, 0, .004f, 1, 2600, 0, .01f, .9f } } },
	[V_SNARE] = { 2, 0, 2, 52, .1f, .9f, {
		{ NOISE, .781f, 0, .075f, 1, 1700, 2600, .02f, 1.1f },
		{ FM, .409f, 0, .05f, 1, 1.5f, .8f, .02f, 1, 1.5f, 0, .02f, 0, .5f, .012f } } },
	[V_HAT] = { 2, 0, 1, 60, .55f, .5f, {
		{ NOISE, .348f, 0, .028f, 0, 7600, 2500, .02f, .75f },
		{ FM, .0402f, 0, .035f, 21.3f, 13.7f, 2.2f, .2f, 17.1f, 9.13f, .8f, .02f, 2, 0, 0 } } },
	[V_WOOD] = { 2, 0, 3, 60, .5f, .9f, {
		{ FM, .332f, 0, .13f, 1, 1, .25f, .02f, 3.93f, 1, .45f, .035f, .8f, .06f, .006f },
		{ NOISE, .083f, 0, .004f, 1, 3000, 0, .01f, 1 } } },
	[V_DROP] = { 1, 0, 3, 72, .75f, 1.2f, {
		{ FM, .54f, .002f, .045f, 1, 2, .3f, .03f, 2, 1, .12f, .03f, .1f, -.55f, .028f } } },
	[V_BASS] = { 2, 0, 2, 33, 0, .15f, {
		{ SAW, .537f, .003f, .42f, .0028f, 230, 1500, .075f, .95f },
		{ FM, .457f, .003f, .5f, 1, 1, .12f, .2f, 1, 1, 0, .1f, 0, 0, 0 } } },
	[V_PLUCK] = { 1, 0, 3, 57, .45f, .8f, {
		{ SAW, .462f, .001f, .30f, .0045f, 380, 5200, .075f, .55f } } },
	[V_STRING] = { 1, 0, 4, 52, .4f, .9f, {
		{ STRING, 1.21f, 0, 2.2f, .30f, 2.8f } } },
	[V_KEYS] = { 1, 0, 4, 57, .35f, .7f, {
		{ FM, .165f, .001f, .75f, 1, 1, 1.15f, .38f, 1, 14, .55f, .11f, .55f, 0, 0 } } },
	[V_BELL] = { 1, 0, 5, 69, .6f, 1.2f, {
		{ FM, .0988f, 0, 1.25f, 1, 3.5f, 1.35f, .55f, 2.76f, 1, .35f, .4f, .3f, 0, 0 } } },
	[V_GLASS] = { 1, 0, 5, 69, .7f, 1.4f, {
		{ FM, .118f, .035f, .95f, 1, 2, .12f, .5f, 1.0035f, 3, .9f, 1.1f, .16f, 0, 0 } } },
	[V_PAD] = { 1, 1, 2, 52, .8f, 1.1f, {
		{ SAW, .187f, .22f, 1.1f, .0062f, 420, 900, .9f, .9f } } },
};

struct note {
	uint8_t kind, shape, from; /* kind 255 = none; from: its first sample in the coming block */
	uint8_t channel;           /* of its shape: 0, 1, or 2 = one half of its waves in each */
	uint8_t bits, waves, line;
	int amp, amp2;             /* how loud it was at the end of the last block, 1 << 26 is full; and the second pair */
	float loud, level, rise, env, fall; /* level: 1 once it has risen */
	uint32_t at[6], step[6];
	const uint32_t *wave;
	float cut, cuts, cutfall, sharp, mode, s1[2], s2[2];
	float index[2], falls[2], second, bend, bends;
	int bent[2];               /* what index was at the end of the last block */
	int size, pos, dull, keep, tune, x1, y1, last;
};
static struct note notes[NOTES];
static uint32_t age[NOTES], ages;
#define strings ((int16_t (*)[LONGEST])(void *)codec_more)
_Static_assert(sizeof(int16_t[STRINGS][LONGEST]) <= CODEC_MORE, "strings");

/* ---------- the notes: scales and chords ---------- */

/* Each mood has a scale of seven steps, the key it begins with, and four chords: how many steps of the scale their lowest note is away */
const struct mood synth_moods[MOODS] = {
	{ { 0, 2, 4, 5, 7, 9, 11 }, 3, { 0, -3, -2, 3 } },  /* major: I V vi IV */
	{ { 0, 2, 4, 6, 7, 9, 11 }, 5, { 0, 0, 1, 1 } },    /* lydian: I II */
	{ { 0, 2, 4, 5, 7, 9, 11 }, 8, { 0, 2, 3, 3 } },    /* major: I iii IV */
	{ { 0, 2, 3, 5, 7, 8, 10 }, 0, { 0, -2, 2, -1 } },  /* minor: i VI III VII */
	{ { 0, 2, 3, 5, 7, 9, 10 }, 5, { 0, 0, 3, 3 } },    /* dorian: i IV */
	{ { 0, 1, 5, 7, 8, 12, 13 }, 7, { 0, 0, 0, 0 } },   /* five steps, japanese */
	{ { 0, 2, 4, 5, 7, 9, 10 }, 2, { 0, -1, 3, 0 } },   /* mixolydian: I VII IV I */
	{ { 0, 3, 5, 7, 10, 12, 15 }, 9, { 0, 0, 0, 0 } },  /* five steps, minor */
};
/* What a shape plays with one corner after the other, in steps above the chord. It goes on where it was with the next round: so a row of seven over
 * four corners is another one each time */
const struct tune synth_tunes[TUNES] = {
	{ 1, { 0 } },
	{ 4, { 0, 2, 4, 7 } },
	{ 4, { 7, 4, 2, 0 } },
	{ 6, { 0, 4, 2, 7, 4, 9 } },
	{ 7, { 4, 7, 2, 8, 4, 0, 6 } },
	{ 8, { 0, 7, 4, 2, 9, 4, 7, 11 } },
};

static float key_of(int shape, uint32_t nth, int also)
{
	const struct shape *s = &now.shape[shape];
	const struct mood *m = &synth_moods[now.mood % MOODS];
	uint32_t bar = synth.bar;
	if (now.tempo > 9) /* fast ones: a chord lasts two bars */
		bar /= 2;
	int step = m->chord[bar % 4] + synth_tunes[s->tune % TUNES].step[nth % synth_tunes[s->tune % TUNES].n] + also + 7, octave = step / 7 - 1;
	int key = voices[s->voice].low + m->key + 12 * octave + m->steps[step % 7] + 12 * ((int)s->height - 1);
	return (float)(m->key > 6 ? key - 12 : key);
}

/* ---------- a note begins ---------- */

#define PART(x) ((int)((x) * 2147483648.0f)) /* 1 << 31 is 1: twice() of a product with it */
static inline int twice(int v, int part) { return high(v, part) * 2; }

static struct note *room(int shape, int most)
{
	int there = 0, oldest = -1, best = 0, least = 0x7fffffff;
	for (int i = 0; i < NOTES; i++) {
		struct note *n = &notes[i];
		if (n->kind != 255 && n->shape == shape && n->fall > .5f) {
			there++;
			if (oldest < 0 || (int32_t)(age[i] - age[oldest]) < 0)
				oldest = i;
		}
		int is = n->kind == 255 ? -1 : n->amp;
		if (is < least) {
			least = is;
			best = i;
		}
	}
	if (there >= most && oldest >= 0) /* it makes way within 4 ms */
		notes[oldest].fall = .45f;
	age[best] = ++ages;
	return &notes[best];
}

static void pluck(struct note *n, const struct layer *l, float hz, float hard)
{
	int line = 0;
	for (int i = 1; i < STRINGS; i++) { /* the one that is free, or that was plucked first */
		uint32_t a = 0, b = 0;
		for (int k = 0; k < NOTES; k++)
			if (notes[k].kind == STRING && &notes[k] != n) {
				if (notes[k].line == i) a = age[k];
				if (notes[k].line == line) b = age[k];
			}
		if (a < b)
			line = i;
	}
	for (int k = 0; k < NOTES; k++)
		if (notes[k].kind == STRING && notes[k].line == line && &notes[k] != n)
			notes[k].kind = 255;
	while (hz < HZ / (LONGEST - 2))
		hz *= 2;
	n->line = (uint8_t)line;
	float all = HZ / hz - l->a - .1f, was = 0, mean = 0, soft = .10f + .32f * hard;
	n->size = (int)all;
	all = all - (float)n->size + .1f;
	n->dull = PART(l->a);
	n->tune = PART((1 - all) / (1 + all));
	n->keep = PART(power(-9.965784f / (hz * l->b * (hz > 400 ? 400 / hz : 1)))); /* a thousandth is left after that time */
	int16_t *s = strings[line];
	for (int i = 0; i < n->size; i++) {
		was += ((float)chance() * (1.0f / 2147483648.0f) - was) * soft;
		s[i] = (int16_t)(was * 15000);
	}
	int near = n->size / 7 + 1; /* where it is plucked: that takes every seventh harmonic away */
	for (int i = n->size - 1; i >= near; i--)
		s[i] = (int16_t)(s[i] - s[i - near]);
	for (int i = 0; i < n->size; i++)
		mean += (float)s[i];
	mean /= (float)n->size;
	for (int i = 0; i < n->size; i++)
		s[i] = (int16_t)((float)s[i] - mean);
}

static void begin(int shape, const struct layer *l, const float *hz, int pitches, float loud, float hard, int channel, int most, int from)
{
	struct note *n = room(shape, most);
	float wide = synth.open > 0 ? 1 + (float)synth.open * (1.0f / 128) : 1;
	memset(n, 0, sizeof(*n));
	n->shape = (uint8_t)shape;
	n->kind = l->kind;
	n->from = (uint8_t)from;
	n->channel = (uint8_t)channel;
	n->loud = loud * l->loud;
	n->env = 1;
	n->rise = l->rise > .0008f ? 1 - falls(l->rise) : 1;
	n->fall = falls(l->fall);
	if (l->kind <= NOISE) { /* the filter; an FM pair has none, and does not look */
		n->mode = l->a;
		n->cut = l->b + (l->kind == SAW ? hz[0] * .5f : 0);
		n->cuts = l->c * wide * (l->kind == SAW ? hard : 1);
		n->cutfall = falls(l->d);
		n->sharp = l->e;
	}
	if (l->kind == SAW) {
		int o = 0;
		n->wave = saws;
		for (float top = SAW_LOW; hz[pitches - 1] > top && o < OCTAVES - 1; top *= 2)
			n->wave += 1 << saw_bits[o++];
		n->bits = saw_bits[o];
		n->waves = (uint8_t)(2 * pitches);
		for (int k = 0; k < 2 * pitches; k++) {
			n->step[k] = (uint32_t)(hz[k / 2] * (1 + (k & 1 ? -l->a : l->a)) * (4294967296.0f / HZ));
			n->at[k] = k ? (uint32_t)chance() : 1u << 31; /* where it goes through zero */
		}
	} else if (l->kind == FM) {
		const float ratio[4] = { l->a, l->b, l->e, l->f };
		for (int k = 0; k < 4; k++)
			n->step[k] = (uint32_t)(hz[0] * ratio[k] * (4294967296.0f / HZ));
		for (int k = 0; k < 2; k++) { /* bent as far as nothing gets beyond what the rate can carry, and less than once round */
			float index = (k ? l->g : l->c) * hard * wide, top = (19000 / hz[0] - ratio[2 * k]) / ratio[2 * k + 1] - 1;
			top = top < 0 ? 0 : top > 6.2f ? 6.2f : top;
			n->index[k] = (index < top ? index : top) * (1 / 6.2831853f);
			n->falls[k] = falls(k ? l->h : l->d);
			n->bent[k] = PART(n->index[k]);
		}
		n->second = hz[0] * l->e < 19000 ? l->i : 0;
		n->bend = l->bend;
		n->bends = l->bends > 0 ? falls(l->bends) : 0;
	} else if (l->kind == STRING) {
		pluck(n, l, hz[0], hard);
	}
}

static const float loud_of[LOUDS + 1] = { 0, .30f, .45f, .67f, 1, 1.5f, 2.24f }; /* 3.5 dB from one to the next */

static void strike(int s, uint32_t corner, int from)
{
	const struct shape *is = &now.shape[s];
	const struct voice *v = &voices[is->voice % VOICES];
	uint32_t nth = synth.struck[s]++;
	float hz[3], hard = (corner ? .80f : 1) + (float)(chance() >> 16) * (.08f / 32768), loud = loud_of[is->loud % (LOUDS + 1)] * hard;
	int pitches = v->chord ? 3 : 1;
	for (int k = 0; k < pitches; k++) {
		static const uint8_t chord[] = { 0, 4, 9 };
		float key = key_of(s, v->chord ? 0 : nth, chord[k]);
		if (is->voice <= V_HAT) /* the drums stay where they are */
			key = (float)(v->low + (is->voice == V_KICK ? synth_moods[now.mood % MOODS].key % 7 : 0) + 5 * ((int)is->height - 1));
		hz[k] = 440 * power((key - 69) * (1.0f / 12));
	}
	for (int l = 0; l < v->layers; l++)
		begin(s, &v->layer[l], hz, pitches, loud, hard, v->chord ? 2 : v->wide > .01f ? nth & 1 : 0, v->most * v->layers, from);
}

/* ---------- a block of each kind ---------- */

/* A pair of waves, one of which bends the other */
static APART void fm(int *to, int count, uint32_t *at, uint32_t sa, uint32_t sb, int bent, int dbent, int amp, int damp)
{
	uint32_t a = at[0], b = at[1];
	const uint32_t *t = sine;
	#pragma GCC unroll 4
	for (; count > 0; count--) {
		b += sb;
		a += sa;
		int v = look(t, a + ((uint32_t)high(look(t, b, SINE_BITS), bent) << 3), SINE_BITS);
		bent += dbent;
		amp += damp;
		*to = more_top(*to, amp, v);
		to++;
	}
	at[0] = a, at[1] = b;
}

/* Two sawtooths, each a quarter as high as it could be */
static APART void two_saws(int *to, int *also, int count, const uint32_t *t, int bits, uint32_t *at, const uint32_t *step)
{
	uint32_t a = at[0], b = at[1], sa = step[0], sb = step[1];
	int less = 32 - bits;
	#pragma GCC unroll 2
	for (; count > 0; count--) {
		a += sa;
		int w = (int)t[a >> less];
		*to += more_part(w, w, (int)(a << bits >> 17)) >> 1;
		to++;
		b += sb;
		w = (int)t[b >> less];
		*also += more_part(w, w, (int)(b << bits >> 17)) >> 1;
		also++;
	}
	at[0] = a, at[1] = b;
}

/* A filter that lets through what is low (mode < 0), or a mixture: 1 = what lies around it, 0 = what is above */
static APART void filter(int *to, const int *from, int count, struct note *n, int c, float amp, float grow, float mode)
{
	float g = (n->cut + n->cuts) * (3.14159265f / HZ), k = n->sharp, s1 = n->s1[c], s2 = n->s2[c];
	g = g < 1.25f ? g : 1.25f;
	g = g * (15 - g * g) / (15 - 6 * g * g); /* its tangent */
	float a1 = 1 / (1 + g * (g + k)), a2 = g * a1, a3 = g * a2;
	if (mode < 0) {
		#pragma GCC unroll 2
		for (; count > 0; count--) {
			float x = (float)*from++, v3 = x - s2, v1 = a1 * s1 + a2 * v3, v2 = s2 + a2 * s1 + a3 * v3;
			s1 = 2 * v1 - s1;
			s2 = 2 * v2 - s2;
			amp += grow;
			*to += (int)(v2 * amp);
			to++;
		}
	} else {
		float around = mode * k, above = 1 - mode;
		for (; count > 0; count--) {
			float x = (float)*from++, v3 = x - s2, v1 = a1 * s1 + a2 * v3, v2 = s2 + a2 * s1 + a3 * v3;
			s1 = 2 * v1 - s1;
			s2 = 2 * v2 - s2;
			amp += grow;
			*to += (int)((around * v1 + above * (x - k * v1 - v2)) * amp);
			to++;
		}
	}
	n->s1[c] = s1, n->s2[c] = s2;
}

/* What was plucked goes round and round, a little duller each time */
static APART void string(int *to, int count, struct note *n, int amp, int damp)
{
	int16_t *s = strings[n->line];
	int p = n->pos, x1 = n->x1, y1 = n->y1, last = n->last, dull = n->dull, keep = n->keep, tune = n->tune;
	while (count > 0) {
		int some = n->size - p < count ? n->size - p : count;
		int16_t *at = s + p;
		count -= some;
		p = p + some < n->size ? p + some : 0;
		for (; some > 0; some--) {
			int is = *at, v = is * 4096, x = twice(v + twice(last - v, dull), keep);
			last = v;
			y1 = twice(x - y1, tune) + x1; /* what is less than a sample */
			x1 = x;
			*at++ = (int16_t)((y1 + 2048) >> 12);
			amp += damp;
			*to = more_low(*to, amp, (int16_t)is);
			to++;
		}
	}
	n->pos = p;
	n->x1 = x1, n->y1 = y1, n->last = last;
}

#define AMP 67108864.0f /* 1 << 26 */

static void block(struct note *n, int channel[2][BLOCK])
{
	int from = n->from, count = BLOCK - from, *to = channel[n->channel & 1] + from;
	n->level += (1 - n->level) * n->rise;
	float is = n->level * n->env * n->loud, was = (float)n->amp * (1 / AMP), each = 1 / (float)count;
	int amp = (int)(is * AMP), damp = (amp - n->amp) / count;
	n->env *= n->fall;
	n->from = 0;
	if (n->kind == FM) {
		uint32_t sa = n->step[0];
		int more = 0;
		if (n->bends > 0) { /* the pitch slides */
			float first = n->bend;
			n->bend *= n->bends;
			more = (int)((float)sa * (n->bend - first)) / (BLOCK / 8); /* in steps of 8 samples */
			sa += (uint32_t)(int)((float)sa * first);
		}
		for (int k = 0; k < 2; k++) {
			n->index[k] *= n->falls[k];
			int bent = PART(n->index[k]), a = k ? n->amp2 : n->amp;
			if (k) {
				amp = (int)((float)amp * n->second);
				damp = (amp - a) / count;
				n->second *= n->falls[1];
				n->amp2 = amp;
				if (amp < 2000 && a < 2000)
					break;
				sa = n->step[2];
				more = 0;
			}
			int was_bent = n->bent[k], dbent = (bent - was_bent) / count, *at = to;
			for (int left = count; left > 0; sa += (uint32_t)more) {
				int some = more && left > 8 ? 8 : left;
				fm(at, some, n->at + 2 * k, sa, n->step[2 * k + 1], was_bent, dbent, a, damp);
				at += some, left -= some, was_bent += dbent * some, a += damp * some;
			}
			n->bent[k] = bent;
		}
		amp = (int)(is * AMP);
	} else if (n->kind == STRING) {
		string(to, count, n, n->amp >> 1, damp >> 1);
	} else {
		int raw[2][BLOCK], both = n->channel > 1;
		memset(raw, 0, both ? sizeof(raw) : sizeof(raw[0]));
		if (n->kind == NOISE)
			for (int i = 0; i < count; i++)
				raw[0][i] = chance() >> 1;
		for (int k = 0; k < n->waves; k += 2)
			two_saws(raw[0], raw[both], count, n->wave, n->bits, n->at + k, n->step + k);
		for (int c = 0; c <= both; c++) /* 1 << 30 came in, 1 << 24 goes out */
			filter(both ? channel[c] + from : to, raw[c], count, n, c, was * (1.0f / 64), (is - was) * each * (1.0f / 64), n->kind == SAW ? -1 : n->mode);
		n->cuts *= n->cutfall;
	}
	n->amp = amp;
	if (n->env < .0015f) /* 56 dB below the beginning */
		n->kind = 255;
}

/* ---------- the echo ---------- */

/* 1 << 18 outside, 1 << 14 in the lines of the echo and of the hall. What is lost is always lost towards 0: else a faint rest would go round for ever */
static inline int16_t kept_as(int v)
{
	v += (int)((uint32_t)(v >> 31) >> 28);
#ifndef SIM
	__asm__("ssat %0, #16, %0, asr #4" : "+r"(v));
	return (int16_t)v;
#else
	return (int16_t)within(v >> 4, 16);
#endif
}

/* From one side to the other, each time a little duller and thinner */
#define ECHO_MOST 6900 /* samples at half the rate: 313 ms */
#define echo_left ((int16_t *)(void *)more_buf)
#define echo_right ((int16_t *)(void *)codec_mem)
static struct { int at, hop, to, there, dull[2], low[2]; } echo; /* there: 0 to 16, how much of it is heard. It fades for a moment when the tempo changes */

static APART void echoes(const int *in, int *l, int *r)
{
	int up = echo.hop == echo.to ? echo.there < 16 : -1, there = echo.there, at = echo.at, from = at - echo.hop;
	int da = echo.dull[0], db = echo.dull[1], la = echo.low[0], lb = echo.low[1];
	from += from < 0 ? ECHO_MOST : 0;
	for (int i = 0; i < HALF; i++) {
		there += up;
		da = more_high(da, 2 * (echo_left[from] * there - da), PART(.55));
		db = more_high(db, 2 * (echo_right[from] * there - db), PART(.55));
		la = more_high(la, da - la, PART(.06));
		lb = more_high(lb, db - lb, PART(.06));
		int a = da - la, b = db - lb;
		echo_left[at] = kept_as(more_high(in[i], 2 * b, PART(.55)));
		echo_right[at] = kept_as(high(2 * a, PART(.72)));
		at = at + 1 < ECHO_MOST ? at + 1 : 0;
		from = from + 1 < ECHO_MOST ? from + 1 : 0;
		l[i] = a;
		r[i] = b;
	}
	echo.dull[0] = da, echo.dull[1] = db, echo.low[0] = la, echo.low[1] = lb;
	echo.at = at;
	echo.there = there;
	if (up < 0) { /* silent now */
		echo.hop = echo.to;
		echo.there = 0;
	}
}

/* ---------- the hall ---------- */

/* A plate, after J. Dattorro (Effect Design, 1997): four short lines make a cloud of each sound, and two long ones that lead into each other keep it.
 * Each line works for 16 samples at a time: so what comes back is that much later, which only makes the hall a little larger. */
#define LINES 12
static const uint16_t line_size[LINES] = { 61, 47, 163, 119, 289, 1913, 773, 1601, 389, 1811, 1142, 1361 };
static struct line { int16_t *s; int n, at; } line[LINES];
static int room_in, damp[2], loop[2][HALF];
static uint32_t turn;
#define KEEPS PART(.70)

/* All that is common to the lines: the part of 16 samples up to the end of the line, and then the rest from its beginning */
#define ALONG(l, more) for (int left = HALF, some; left && (some = (l)->n - (l)->at < left ? (l)->n - (l)->at : left, 1); \
	left -= some, (l)->at = (l)->at + some < (l)->n ? (l)->at + some : 0) for (int16_t *s = (l)->s + (l)->at, *end = s + some; s < end; s++, more)

static APART void passes(int which, int *x, int g) /* everything gets through, but spread out */
{
	struct line *l = &line[which];
	ALONG(l, x++) {
		int d = *s, v = more_high(*x, d * -32, g);
		*s = kept_as(v);
		*x = more_high(d * 16, 2 * v, g);
	}
}

static APART void waits(int which, int *x, int part)
{
	struct line *l = &line[which];
	ALONG(l, x++) {
		int d = *s;
		*s = kept_as(*x);
		*x = high(d * 32, part);
	}
}

/* the same as passes(), but its length goes to and fro by 6 samples, so that nothing rings. by: 256 are one */
static APART void sways(int which, int *x, int g, int by)
{
	struct line *l = &line[which];
	int16_t *s = l->s;
	int at = l->at, a = at + (by >> 8), part = by & 255, n = l->n;
	a -= a >= n ? n : 0;
	for (int i = 0; i < HALF; i++, x++) {
		int was = s[a];
		a = a + 1 < n ? a + 1 : 0;
		int d = was * 16 + ((s[a] - was) * part >> 4), v = more_high(*x, d * -2, g);
		s[at] = kept_as(v);
		*x = more_high(d, 2 * v, g);
		at = at + 1 < n ? at + 1 : 0;
	}
	l->at = at;
}

/* What is heard comes to the echo in out: seven places in the lines. The first three are added, the others taken away */
__attribute__((optimize("no-ivopts"))) static APART void places(const uint16_t which[7][2], int *out)
{
	for (int done = 0; done < HALF;) {
		const int16_t *p[7];
		int some = HALF - done;
		for (int k = 0; k < 7; k++) {
			const struct line *l = &line[which[k][0]];
			int i = l->at - (HALF - 1) + done - which[k][1];
			i += i < 0 ? l->n : 0;
			p[k] = l->s + i;
			some = l->n - i < some ? l->n - i : some;
		}
		const int16_t *a = p[0], *b = p[1], *c = p[2], *d = p[3], *e = p[4], *f = p[5], *g = p[6];
		for (int i = 0; i < some; i++)
			out[i] += (a[i] + b[i] + c[i] - d[i] - e[i] - f[i] - g[i]) * 10; /* 0.6 of it */
		out += some;
		done += some;
	}
}

static void hall(const int *in, int *l, int *r)
{
	static const uint16_t left[7][2] = { { 9, 114 }, { 9, 1277 }, { 11, 859 }, { 10, 822 }, { 5, 855 }, { 6, 80 }, { 7, 458 } },
		right[7][2] = { { 5, 152 }, { 5, 1558 }, { 7, 1150 }, { 6, 528 }, { 9, 907 }, { 10, 144 }, { 11, 52 } };
	int x[HALF], a[HALF], b[HALF];
	turn += (uint32_t)(HALF * .7f * (4294967296.0f / (HZ / 2)));
	int by = 7 * 256 + high(look(sine, turn, SINE_BITS), 24 * 256), by2 = 7 * 256 + high(look(sine, turn + 0x55555555u, SINE_BITS), 24 * 256);
	for (int i = 0; i < HALF; i++)
		x[i] = room_in = more_high(room_in, 2 * (in[i] - room_in), PART(.8));
	passes(0, x, PART(.75));
	passes(1, x, PART(.75));
	passes(2, x, PART(.625));
	passes(3, x, PART(.625));
	for (int i = 0; i < HALF; i++) {
		a[i] = x[i] + loop[1][i];
		b[i] = x[i] + loop[0][i];
	}
	sways(4, a, PART(-.7), by);
	sways(8, b, PART(-.7), by2);
	waits(5, a, PART(.9999));
	waits(9, b, PART(.9999));
	for (int i = 0; i < HALF; i++) {
		a[i] = high(2 * (damp[0] = more_high(damp[0], 2 * (a[i] - damp[0]), PART(.62))), KEEPS);
		b[i] = high(2 * (damp[1] = more_high(damp[1], 2 * (b[i] - damp[1]), PART(.62))), KEEPS);
	}
	passes(6, a, PART(.5));
	passes(10, b, PART(.5));
	waits(7, a, KEEPS);
	waits(11, b, KEEPS);
	memcpy(loop[0], a, sizeof(a));
	memcpy(loop[1], b, sizeof(b));
	places(left, l);
	places(right, r);
}

/* 16 samples behind three older ones become 32: 1 << 18 in, 1 << 23 out, added to what is there */
static APART void back(int *to, const int *in, int *old)
{
	int a = old[0], b = old[1], c = old[2];
	for (int i = 0; i < HALF; i++) {
		int d = *in++;
		to[0] += b * 32;
		to[1] += (9 * (b + c) - a - d) * 2;
		to += 2;
		a = b, b = c, c = d;
	}
	old[0] = a, old[1] = b, old[2] = c;
}

/* ---------- all of it ---------- */

static float opens, f1[2], f2[2], gain;
static int sent[SHAPES], older[2][3]; /* the last sample of a shape's sum, for the half rate; and the last ones of the hall */
static const float hall_of[ECHOES] = { 0, .16f, .30f, .48f, .75f }, echo_of[ECHOES] = { 0, .10f, .24f, .42f, .62f };
static const float near[ECHOES] = { 1, .95f, .85f, .72f, .58f }; /* what is far away is less loud itself */

void synth_open(uint32_t *room)
{
	static int16_t *const place[] = {
		(int16_t *)(void *)(codec_mem + ECHO_MOST / 2), (int16_t *)(void *)song_in, (int16_t *)(void *)(shared_buf + SHARED_BUF - 6144),
	};
	static const uint8_t lies[LINES] = { 1, 0, 1, 1, 2, 1, 2, 2, 2, 1, 0, 0 }; /* 2550 samples, 4067 and 3052: there is no more room */
	int used[3] = { 0, 0, 0 };
	saws = room;
	tables();
	memset(&synth, 0, sizeof(synth));
	memset(codec_mem, 0, CODEC_MEM);
	memset(codec_more, 0, CODEC_MORE);
	memset(more_buf, 0, 2 * ECHO_MOST);
	memset(song_in, 0, INBUF);
	memset(shared_buf + SHARED_BUF - 6144, 0, 6144);
	for (int i = 0; i < LINES; i++) {
		line[i] = (struct line){ place[lies[i]] + used[lies[i]], line_size[i], 0 };
		used[lies[i]] += line_size[i];
	}
	for (int i = 0; i < NOTES; i++)
		notes[i].kind = 255;
	synth.noise = 1;
	gain = 1;
}

void synth_play(const struct pattern *p)
{
	for (int i = 0; i < NOTES; i++) { /* what has sounded in another key or voice makes way: a third of it is left after 50 ms */
		const struct shape *was = &now.shape[notes[i].shape], *is = &p->shape[notes[i].shape];
		float soon = falls(.05f);
		if (notes[i].kind != 255 && (p->mood != now.mood || is->voice != was->voice) && notes[i].fall > soon)
			notes[i].fall = soon;
	}
	now = *p;
	float bar = 4 * 60 * HZ / (float)TEMPO(p->tempo);
	synth.step = (uint32_t)(4294967296.0f / bar + .5f);
	int half = (int)(bar * .5f);
	echo.to = half / 8 < ECHO_MOST - 8 ? half / 8 : half / 12 < ECHO_MOST - 8 ? half / 12 : half / 16;
	if (!echo.hop)
		echo.hop = echo.to;
}

void synth_start(void)
{
	synth.at = 0u - synth.step; /* the first sample is that of the first corners */
	synth.bar = ~0u;
	memset(synth.struck, 0, sizeof(synth.struck));
	synth.runs = 1;
	synth.quiet = 0;
}

void synth_strike(int shape)
{
	synth.quiet = 0;
	if (now.shape[shape].corners)
		strike(shape, 0, 0);
}

static void turn_on(void)
{
	uint32_t was = synth.at;
	synth.at += BLOCK * synth.step;
	if (synth.at < was)
		synth.bar++;
	for (int s = 0; s < SHAPES; s++) {
		uint32_t n = now.shape[s].corners, step = synth.step * n;
		if (!n)
			continue;
		uint32_t to_next = (0u - was * n - 1) / step; /* how many samples until it has gone on by one corner */
		if (to_next < BLOCK) {
			uint32_t at = was + (to_next + 1) * synth.step;
			strike(s, (uint32_t)((uint64_t)at * n >> 32), (int)to_next);
		}
	}
}

/* The two channels of a shape go to the left and to the right, and what is far away also into the echo and the hall */
static APART void spread(int s, int channel[2][BLOCK], int *left, int *right, int *to_echo, int *to_hall)
{
	const struct shape *is = &now.shape[s];
	const struct voice *v = &voices[is->voice % VOICES];
	float far = near[is->echo % ECHOES], w = .7f * v->wide;
	int more = PART(far * root((1 + w) * .4999f)), less = PART(far * root((1 - w) * .4999f)), was = sent[s];
	if (s & 1) { /* they answer each other from the two sides */
		int t = more;
		more = less, less = t;
	}
	/* what is sent is the sum of two samples and half of those beside them, 4 in all: 1 << 26 is 1, and becomes 1 << 18 */
	int e = (int)(echo_of[is->echo % ECHOES] * 1.41f * 16777216), h = (int)(hall_of[is->echo % ECHOES] * v->wet * 1.41f * 16777216);
	const int *a = channel[0], *b = channel[1];
	for (int i = 0; i < HALF; i++) {
		int a0 = a[0], b0 = b[0], a1 = a[1], b1 = b[1], m0 = a0 + b0, m1 = a1 + b1, sum = was + 2 * m0 + m1;
		a += 2, b += 2;
		was = m1;
		left[0] = more_high(more_high(left[0], a0, more), b0, less);
		left[1] = more_high(more_high(left[1], a1, more), b1, less);
		left += 2;
		right[0] = more_high(more_high(right[0], a0, less), b0, more);
		right[1] = more_high(more_high(right[1], a1, less), b1, more);
		right += 2;
		*to_echo = more_high(*to_echo, sum, e);
		to_echo++;
		*to_hall = more_high(*to_hall, sum, h);
		to_hall++;
	}
	sent[s] = was;
}

/* Tilting the player closes this one. o: 0 = open, 1 = closed */
static APART void muffle(int *x, int c, float o)
{
	float g = 16500 * power(-6.4f * o) * (3.14159265f / HZ), k = 1.25f - .75f * o, s1 = f1[c], s2 = f2[c];
	g = g < 1.25f ? g : 1.25f;
	g = g * (15 - g * g) / (15 - 6 * g * g);
	float a1 = 1 / (1 + g * (g + k)), a2 = g * a1, a3 = g * a2;
	for (int i = 0; i < BLOCK; i++) {
		float v3 = (float)x[i] - s2, v1 = a1 * s1 + a2 * v3, v2 = s2 + a2 * s1 + a3 * v3;
		s1 = 2 * v1 - s1;
		s2 = 2 * v2 - s2;
		x[i] = (int)v2;
	}
	f1[c] = s1, f2[c] = s2;
}

#define MASTER .85f
static int below[2]; /* what is lower than 14 Hz: 1 << 28 */

static inline int16_t soft(int v, int g) /* 1 << 23 and 1 << 30 give 1 << 21, and that is the most there is */
{
	int x = within(high(v, g), 22) * 512; /* 1 << 30 */
	return (int16_t)high_round((x + (x >> 1)) / 16 - high(high(x, x), x) / 2, 32000 << 6);
}

/* The limiter: what is louder than that for a while gets less, and single peaks are rounded. Returns how loud it was, 1 << 23 */
static APART int out(int16_t *to, const int *left, const int *right)
{
	int most = 0;
	for (int i = 0; i < BLOCK; i += 2) {
		int l = left[i], r = right[i + 1];
		l = l < 0 ? -l : l;
		r = r < 0 ? -r : r;
		most = l > most ? l : most;
		most = r > most ? r : most;
	}
	float loud = (float)most * (MASTER / 8388608), want = loud > .90f ? .90f / loud : 1, was = gain;
	gain += (want - gain) * (want < gain ? .25f : .005f);
	/* two thirds, so that 1 is where the curve is level: 1.5 x - x * x * x / 2. And nothing below 14 Hz */
	int g = (int)(was * (MASTER * 2 / 3 * 1073741824)), dg = (int)((gain - was) * (MASTER * 2 / 3 * 1073741824)) / BLOCK, dl = below[0], dr = below[1];
	for (int i = 0; i < BLOCK; i++) {
		g += dg;
		int l = *left++ - (dl >> 5), r = *right++ - (dr >> 5);
		dl += l >> 4;
		dr += r >> 4;
		*to++ = soft(l, g);
		*to++ = soft(r, g);
	}
	below[0] = dl, below[1] = dr;
	return most;
}

void synth_piece(int16_t *to, int frames)
{
	int loudest = 0;
	for (; frames > 0; frames -= BLOCK, to += 2 * BLOCK) {
		int left[BLOCK] = { 0 }, right[BLOCK] = { 0 }, to_echo[HALF] = { 0 }, to_hall[HALF] = { 0 }, wet[2][HALF], channel[2][BLOCK];
		if (synth.runs)
			turn_on();
		opens += ((float)synth.open - opens) * .01f;
		for (int s = 0; s < SHAPES; s++) {
			int any = 0;
			for (int i = 0; i < NOTES; i++)
				if (notes[i].kind != 255 && notes[i].shape == s) {
					if (!any++)
						memset(channel, 0, sizeof(channel));
					block(&notes[i], channel);
				}
			if (any)
				spread(s, channel, left, right, to_echo, to_hall);
			else
				sent[s] = 0;
		}
		echoes(to_echo, wet[0], wet[1]);
		for (int i = 0; i < HALF; i++) /* the echo sounds in the hall, too */
			to_hall[i] += (wet[0][i] + wet[1][i]) >> 3;
		hall(to_hall, wet[0], wet[1]);
		back(left, wet[0], older[0]);
		back(right, wet[1], older[1]);
		if (opens < -1) {
			muffle(left, 0, -opens * (1.0f / 256));
			muffle(right, 1, -opens * (1.0f / 256));
		}
		int most = out(to, left, right);
		loudest = most > loudest ? most : loudest;
	}
	synth.quiet = loudest > 3000 || synth.runs ? 0 : synth.quiet < 255 ? synth.quiet + 1 : 255; /* 3000: ten steps of 16 bits, 70 dB below the loudest */
}
