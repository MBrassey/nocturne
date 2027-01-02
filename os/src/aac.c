/* AAC-LC, one or two channels. Of HE-AAC, which adds the highest tones from a description of them, it plays the rest. */
#include <string.h>
#include "codec.h"
#include "bits.h"
#include "halve.h"
#include "aac.h"
#include "aac_tables.h"
#include "player.h"
#include "audio.h"

#define LINES AAC_BLOCK /* of the spectrum: one for each sample */
#define SHORT 128       /* or eight times as many, each for a short window */
#define MOST_BANDS 120  /* of a channel */
enum { ONLY_LONG, LONG_START, EIGHT_SHORT, LONG_STOP };
enum { ZERO, ESCAPES = 11, SCALES, NOISE, INTENSITY2, INTENSITY };

struct filter { uint8_t window, from, to, order, down, fine; int8_t coef[12]; };
struct channel {
	uint8_t seq, shape, was; /* the window sequence, the window's shape and that of the block before */
	uint8_t bands, groups, group[8]; /* bands in use; groups of short windows with common scales, and how many windows each has */
	uint8_t book[MOST_BANDS];
	int16_t scale[MOST_BANDS];
	uint8_t filters;
	struct filter filter[8];
};
struct aac {
	float line[2][LINES], past[2][LINES]; /* past: the second half of the last block, which fades out while this one fades in */
	struct channel ch[2];
	uint8_t common[MOST_BANDS]; /* 1 = the channels are packed as sum and difference */
	uint16_t edge[2][53];       /* the first line of each band, with long and with short windows; ends with their number */
	uint8_t edges[2];           /* the number of bands */
	uint8_t rate, stated;       /* stated: `common` was sent for each band */
	uint32_t bit, end, noise;
};
static struct aac *const a = (struct aac *)codec_mem;
_Static_assert(sizeof(struct aac) <= CODEC_MEM, "size");

/* made for each song */
struct tables {
	float sine[LINES / 2 + 1];                        /* sin(0..pi/2) */
	float slow[2][LINES / 2], quick[2][SHORT / 2]; /* the lower half of the fading-in edges, long and short, of both shapes */
	float pow43[129];                                 /* x^(4/3) */
};
static struct tables *const t = (struct tables *)codec_more;
_Static_assert(sizeof(struct tables) <= CODEC_MORE, "size");

/* ---------- mathematics ---------- */

static inline float root(float x)
{
#ifdef SIM
	return __builtin_sqrtf(x);
#else
	__asm__("vsqrt.f32 %0, %0" : "+t"(x));
	return x;
#endif
}

/* x^(4/3), 0 to 8191. Large ones from the nearest multiple of 8 or 64, and two terms of the series for the rest */
static float pow43(int x)
{
	if (x <= 128)
		return t->pow43[x];
	int down = x < 1024 ? 3 : 6, n = (x + (1 << down) / 2) >> down;
	float r = (float)(x - (n << down)) / (float)(n << down);
	return t->pow43[n] * (1 + r * (4.f / 3 + r * (2.f / 9))) * (down == 3 ? 16.f : 256.f);
}

/* sin(pi * x), 0 to 1/2 */
static float sine(float x)
{
	float s = 1;
	x *= 3.14159265f;
	for (int k = 14; k; k -= 2)
		s = 1 - x * x / (float)(k * (k + 1)) * s;
	return x * s;
}

/* The Kaiser-Bessel window's lower half: roots of the running sum of a bell curve */
ONCE static void kaiser(float *w, int half, float alpha)
{
	float sum = 0, last = 0;
	for (int i = 0; i <= half; i++) {
		float d = 1 - (float)i / (float)half, y = (1 - d * d) * alpha * alpha * 2.46740110f, s = 1;
		for (int k = 28; k; k--)
			s = 1 + s * y / (float)(k * k);
		last = s;
		if (i < half)
			w[i] = sum += s;
	}
	for (int i = 0; i < half; i++)
		w[i] = root(w[i] / (2 * sum + last));
}

static float power(int n) /* 2^(n/4) */
{
	static const float part[4] = { 1, 1.18920712f, 1.41421356f, 1.68179283f };
	union { uint32_t u; float f; } v = { (uint32_t)((n >> 2) + 127) << 23 };
	return v.f * part[n & 3];
}

/* (cos, sin) of pi * i / 1024, for i up to 1024 */
static inline void turn(int i, float *c, float *s)
{
	if (i <= LINES / 2) {
		*c = t->sine[LINES / 2 - i];
		*s = t->sine[i];
	} else {
		*c = -t->sine[i - LINES / 2];
		*s = t->sine[LINES - i];
	}
}

/* Fourier transform of n complex numbers, a power of 2, in place */
static void fourier(float *z, int n)
{
	for (int i = 1, j = 0; i < n; i++) {
		int bit = n >> 1;
		for (; j & bit; bit >>= 1)
			j ^= bit;
		j ^= bit;
		if (i < j) {
			float re = z[2 * i], im = z[2 * i + 1];
			z[2 * i] = z[2 * j];
			z[2 * i + 1] = z[2 * j + 1];
			z[2 * j] = re;
			z[2 * j + 1] = im;
		}
	}
	for (int half = 1; half < n; half *= 2)
		for (int k = 0; k < half; k++) {
			float c, s;
			turn(k * (LINES / half), &c, &s);
			for (float *p = z + 2 * k; p < z + 2 * n; p += 4 * half) {
				float *q = p + 2 * half, re = q[0] * c + q[1] * s, im = q[1] * c - q[0] * s;
				q[0] = p[0] - re;
				q[1] = p[1] - im;
				p[0] += re;
				p[1] += im;
			}
		}
}

/* Every second number, those at odd places, in reverse order */
static void reverse(float *x, int n)
{
	for (float *p = x + 1, *q = x + n - 1; p < q; p += 2, q -= 2) {
		float v = *p;
		*p = *q;
		*q = v;
	}
}

/* x[i] = sum of x[k] * cos(pi / n * (i + 1/2) * (k + 1/2)) / n, in place, by a Fourier transform of a quarter of the length
 * of the window. It holds the second quarter of what the window will be laid over, and backwards the last; the others mirror them. */
static void transform(float *x, int n)
{
	int step = LINES / n;
	float c1 = sine(.25f / (float)n), c0 = root(1 - c1 * c1), scale = 1 / (float)n;
	reverse(x, n);
	for (int i = 0; i < n / 2; i++) {
		float c, s, re = x[2 * i] * scale, im = x[2 * i + 1] * scale, cc, ss;
		turn(i * step, &c, &s);
		cc = c * c0 - s * c1;
		ss = s * c0 + c * c1;
		x[2 * i] = re * cc + im * ss;
		x[2 * i + 1] = im * cc - re * ss;
	}
	fourier(x, n / 2);
	for (int i = 0; i < n / 2; i++) {
		float c, s, re = x[2 * i], im = x[2 * i + 1];
		turn(i * step, &c, &s);
		x[2 * i] = re * c + im * s;
		x[2 * i + 1] = re * s - im * c;
	}
	reverse(x, n);
}

/* ---------- unpacking a block ---------- */

static uint32_t get(int n) { return take(song_in + song.at, &a->bit, n); }

/* The next code of a book: its place in the order of the codes */
static int code(int book)
{
	const uint8_t *count = code_count + code_count_at[book - 1];
	uint32_t w = peek(song_in + song.at, a->bit);
	int c = 0, first = 0, at = 0;
	for (;; w <<= 1) { /* a book has no gaps: some length fits */
		int n = *count++;
		a->bit++;
		c = c << 1 | (int)(w >> 31);
		if (c - first < n)
			return at + c - first;
		at += n;
		first = (first + n) << 1;
	}
}

static int difference(void) { return code_meaning[code_meaning_at[SCALES - 1] + code(SCALES)] - 60; }

/* which windows, and how many bands of them are in use */
static int windows(struct channel *h)
{
	get(1);
	h->seq = (uint8_t)get(2);
	h->shape = (uint8_t)get(1);
	h->groups = h->group[0] = 1;
	if (h->seq == EIGHT_SHORT) {
		h->bands = (uint8_t)get(4);
		for (int i = 0; i < 7; i++)
			if (get(1))
				h->group[h->groups - 1]++;
			else
				h->group[h->groups++] = 1;
	} else {
		h->bands = (uint8_t)get(6);
		if (get(1)) /* prediction: not in LC */
			return 0;
	}
	return h->bands <= a->edges[h->seq == EIGHT_SHORT];
}

/* the code book of each band */
static int books(struct channel *h)
{
	int bits = h->seq == EIGHT_SHORT ? 3 : 5;
	for (int g = 0; g < h->groups; g++)
		for (int b = 0; b < h->bands;) {
			int book = (int)get(4), n = 0, more;
			do
				n += more = (int)get(bits);
			while (more == (1 << bits) - 1 && a->bit < a->end);
			if (book == SCALES || n > h->bands - b || a->bit > a->end)
				return 0;
			while (n--)
				h->book[g * h->bands + b++] = (uint8_t)book;
		}
	return 1;
}

/* how loud each band is: differences from the one before, counted apart for sound, noise and direction */
static int scales(struct channel *h, int gain)
{
	int noise = gain - 90, direction = 0, first = 1;
	for (int i = 0; i < h->groups * h->bands; i++) {
		int v = 0, book = h->book[i];
		if (book >= INTENSITY2) {
			v = direction += difference();
		} else if (book == NOISE) {
			v = noise += first ? (int)get(9) - 256 : difference();
			first = 0;
		} else if (book != ZERO) {
			v = gain += difference();
			if (v < 0 || v > 255)
				return 0;
		}
		if (v < -400 || v > 400 || a->bit > a->end)
			return 0;
		h->scale[i] = (int16_t)v;
	}
	return 1;
}

static int filters(struct channel *h)
{
	int brief = h->seq == EIGHT_SHORT;
	h->filters = 0;
	for (int w = 0; w < (brief ? 8 : 1); w++) {
		int n = (int)get(brief ? 1 : 2), fine = n ? (int)get(1) : 0, top = a->edges[brief];
		for (; n--;) {
			struct filter *f = &h->filter[h->filters];
			int len = (int)get(brief ? 4 : 6), bits;
			f->window = (uint8_t)w;
			f->fine = (uint8_t)fine;
			f->to = (uint8_t)top;
			f->from = (uint8_t)(top = top > len ? top - len : 0);
			f->order = (uint8_t)get(brief ? 3 : 5);
			if (!f->order)
				continue;
			f->down = (uint8_t)get(1);
			bits = 3 + fine - (int)get(1);
			if (f->order > 12)
				return 0;
			for (int i = 0; i < f->order; i++)
				f->coef[i] = (int8_t)extend(get(bits), bits);
			h->filters++;
		}
	}
	return a->bit <= a->end;
}

/* The next two or four lines from a book */
static inline int lines(int book, float *x, float gain)
{
	static const uint8_t base[ESCAPES] = { 3, 3, 3, 3, 9, 9, 8, 8, 13, 13, 17 };
	int at = code(book), v = code_meaning[code_meaning_at[book - 1] + at], n = book < 5 ? 4 : 2, q[4];
	int with_sign = book < 3 ? 1 : book == 5 || book == 6 ? 4 : 0;
	if (book == ESCAPES)
		v |= (code_high[at >> 3] >> (at & 7) & 1) << 8;
	for (int i = n; i--;) {
		q[i] = v % base[book - 1] - with_sign;
		v /= base[book - 1];
	}
	if (!with_sign)
		for (int i = 0; i < n; i++)
			if (q[i] && get(1))
				q[i] = -q[i];
	for (int i = 0; i < n; i++) {
		int m = q[i] < 0 ? -q[i] : q[i];
		if (!m)
			continue;
		if (m == 16 && book == ESCAPES) {
			int bits = 4;
			while (get(1) && bits < 12)
				bits++;
			m = 1 << bits | (int)get(bits);
		}
		x[i] = (q[i] < 0 ? -pow43(m) : pow43(m)) * gain;
	}
	return n;
}

static void noise(float *x, int n, float gain)
{
	float sum = 0;
	for (int i = 0; i < n; i++) {
		a->noise = a->noise * 1664525 + 1013904223;
		x[i] = (float)((int32_t)a->noise >> 16);
		sum += x[i] * x[i];
	}
	gain /= root(sum + 1);
	for (int i = 0; i < n; i++)
		x[i] *= gain;
}

static int spectrum(struct channel *h, float *x)
{
	const uint16_t *edge = a->edge[h->seq == EIGHT_SHORT];
	memset(x, 0, sizeof(a->line[0]));
	for (int g = 0, i = 0; g < h->groups; x += SHORT * h->group[g++])
		for (int b = 0; b < h->bands; b++, i++) {
			int book = h->book[i], n = edge[b + 1] - edge[b];
			if (book == ZERO || book >= INTENSITY2)
				continue;
			float gain = power(h->scale[i] - (book == NOISE ? 0 : 100));
			for (int w = 0; w < h->group[g]; w++) {
				float *p = x + SHORT * w + edge[b];
				if (book == NOISE)
					noise(p, n, gain);
				else
					for (int k = 0; k < n && a->bit <= a->end; k += lines(book, p + k, gain))
						;
			}
		}
	return a->bit <= a->end;
}

/* One channel. It has its windows already if they are common to both. */
static int channel(int c, int common)
{
	struct channel *h = &a->ch[c];
	int gain = (int)get(8), pulses = 0, place = 0, where[4], much[4];
	if ((!common && !windows(h)) || !books(h) || !scales(h, gain))
		return 0;
	if (get(1)) { /* single lines that were made smaller to fit in a book */
		pulses = (int)get(2) + 1;
		int b = (int)get(6);
		if (h->seq == EIGHT_SHORT || b >= a->edges[0])
			return 0;
		place = a->edge[0][b];
		for (int i = 0; i < pulses; i++) {
			where[i] = place += (int)get(5);
			much[i] = (int)get(4);
		}
		if (place >= LINES)
			return 0;
	}
	h->filters = 0;
	if (get(1) && !filters(h))
		return 0;
	if (get(1)) /* gain control: not in LC */
		return 0;
	if (!spectrum(h, a->line[c]))
		return 0;
	for (int i = 0, b = 0; i < pulses; i++) {
		float *p = &a->line[c][where[i]], v = *p < 0 ? -*p : *p;
		while (b < h->bands && a->edge[0][b + 1] <= where[i])
			b++;
		if (b == h->bands || h->book[b] == ZERO || h->book[b] >= SCALES)
			continue;
		float gain = power(h->scale[b] - 100), q = v / gain;
		int m = (int)(root(q * root(q)) + .5f) + much[i];
		v = pow43(m > 8191 ? 8191 : m) * gain;
		*p = *p > 0 ? v : -v;
	}
	return 1;
}

/* ---------- from the spectrum to the sound ---------- */

/* Both channels from what they have in common */
static void combine(void)
{
	const struct channel *l = &a->ch[0], *r = &a->ch[1];
	const uint16_t *edge = a->edge[l->seq == EIGHT_SHORT];
	float *x = a->line[0], *y = a->line[1];
	for (int g = 0, i = 0; g < l->groups; x += SHORT * l->group[g], y += SHORT * l->group[g], g++)
		for (int b = 0; b < l->bands; b++, i++) {
			int book = r->book[i], both = a->common[i];
			float f = 0;
			if (book >= INTENSITY2)
				f = (book == INTENSITY) != (both && a->stated) ? power(-r->scale[i]) : -power(-r->scale[i]);
			else if (!both || (book == NOISE) != (l->book[i] == NOISE))
				continue;
			else if (book == NOISE) /* the same noise */
				f = power(r->scale[i] - l->scale[i]);
			for (int w = 0; w < l->group[g]; w++)
				for (int k = edge[b]; k < edge[b + 1]; k++) {
					float *p = x + SHORT * w + k, *q = y + SHORT * w + k, v = *p;
					if (f != 0) {
						*q = v * f;
					} else {
						*p = v + *q;
						*q = v - *q;
					}
				}
		}
}

/* Undoes a prediction along the spectrum, which keeps noise from being heard ahead of a sudden sound */
static void shape(const struct channel *h, const struct filter *f, float *x)
{
	int brief = h->seq == EIGHT_SHORT, most = tns_bands[brief][a->rate], step = f->down ? -1 : 1;
	most = most < h->bands ? most : h->bands;
	int from = a->edge[brief][f->from < most ? f->from : most], n = a->edge[brief][f->to < most ? f->to : most] - from;
	float c[12], half = f->fine ? 8 : 4;
	for (int m = 0; m < f->order; m++) {
		float v = (float)f->coef[m], k = v < 0 ? -sine(-v / (2 * half + 1)) : sine(v / (2 * half - 1));
		for (int i = 0; i < m - i; i++) {
			float p = c[i], q = c[m - 1 - i];
			c[i] = p + k * q;
			c[m - 1 - i] = q + k * p;
		}
		c[m] = k;
	}
	x += f->window * SHORT + (f->down ? from + n - 1 : from);
	for (int i = 0; i < n; i++, x += step) {
		float v = *x;
		for (int k = 0; k < f->order && k < i; k++)
			v -= c[k] * x[-step * (k + 1)];
		*x = v;
	}
}

/* The part of block i of the eight that lies in this half (0) or the next (1), into `to` */
static void lay(float *to, int half, const float *x, int i, const float *in, const float *out)
{
	int at = 448 + SHORT * i - LINES * half;
	for (int n = 0; n < SHORT / 2; n++) {
		float u = x[SHORT / 2 + n], v = -x[SHORT / 2 - 1 - n];
		const struct { int at; float v; } p[4] = {
			{ n, u * in[n] }, { SHORT - 1 - n, -u * root(1 - in[n] * in[n]) },
			{ SHORT + n, v * root(1 - out[n] * out[n]) }, { 2 * SHORT - 1 - n, v * out[n] },
		};
		for (int k = 0; k < 4; k++)
			if (at + p[k].at >= 0 && at + p[k].at < LINES)
				to[at + p[k].at] += p[k].v;
	}
}

static void sound(int c, int16_t *to, int channels)
{
	struct channel *h = &a->ch[c];
	float *x = a->line[c], *past = a->past[c];
	const float *quick = t->quick[h->shape], *before = t->quick[h->was];
	for (int i = 0; i < h->filters; i++)
		shape(h, &h->filter[i], x);
	if (h->seq == EIGHT_SHORT) {
		for (int i = 0; i < 8; i++)
			transform(x + SHORT * i, SHORT);
		for (int i = 0; i < 5; i++)
			lay(past, 0, x + SHORT * i, i, i ? quick : before, quick);
		for (int i = 0; i < LINES; i++)
			to[i * channels] = rounded(past[i]);
		memset(past, 0, sizeof(a->past[0]));
		for (int i = 3; i < 8; i++)
			lay(past, 1, x + SHORT * i, i, quick, quick);
	} else {
		transform(x, LINES);
		for (int n = 0; n < LINES / 2; n++) {
			float u = x[LINES / 2 + n], v = -x[LINES / 2 - 1 - n], lo, hi;
			lo = h->seq != LONG_STOP ? t->slow[h->was][n] : n < 448 ? 0 : before[n - 448];
			hi = root(1 - lo * lo);
			to[n * channels] = rounded(past[n] + u * lo);
			to[(LINES - 1 - n) * channels] = rounded(past[LINES - 1 - n] - u * hi);
			lo = h->seq != LONG_START ? t->slow[h->shape][n] : n < 448 ? 0 : quick[n - 448];
			hi = root(1 - lo * lo);
			past[n] = v * hi;
			past[LINES - 1 - n] = v * lo;
		}
	}
	h->was = h->shape;
}

/* ---------- blocks ---------- */

uint32_t aac_hz(int rate)
{
	uint32_t hz = rate < 13 ? aac_rate[rate] * 25u : 0;
	return audio_divider(hz) ? hz : 0;
}

void aac_silence(void)
{
	memset(a->past, 0, sizeof(a->past));
	halve_afresh();
}

void aac_open(void) { halve_open(); }
uint32_t aac_halved(int16_t *to, uint32_t n) { return halve(to, n); }

ONCE void aac_begin(int rate)
{
	memset(a, 0, sizeof(*a));
	a->rate = (uint8_t)rate;
	for (int i = 0; i < 2; i++) {
		const uint8_t *w = band_width + band_width_at[band_list[i][rate]];
		int n = 0;
		for (; w[n]; n++)
			a->edge[i][n + 1] = (uint16_t)(a->edge[i][n] + 4 * w[n]);
		a->edges[i] = (uint8_t)n;
	}
	for (int i = 0; i <= LINES / 2; i++)
		t->sine[i] = sine((float)i / LINES);
	for (int i = 0; i < LINES / 2; i++)
		t->slow[0][i] = sine(((float)i + .5f) / (2 * LINES));
	for (int i = 0; i < SHORT / 2; i++)
		t->quick[0][i] = sine(((float)i + .5f) / (2 * SHORT));
	float root = 1; /* the cube root of i, by Newton's method from the last one */
	t->pow43[0] = 0; /* pulses may ask for it */
	for (int i = 1; i <= 128; i++) {
		for (int k = 0; k < 4; k++)
			root -= (root - (float)i / (root * root)) / 3;
		t->pow43[i] = (float)i * root;
	}
	wdt_feed();
	kaiser(t->slow[1], LINES / 2, 4);
	wdt_feed();
	kaiser(t->quick[1], SHORT / 2, 6);
}

/* one channel, or two with what they have in common */
static int element(int channels)
{
	int common = 0;
	get(4);
	a->stated = 0;
	memset(a->common, 0, sizeof(a->common));
	if (channels == 2 && (common = (int)get(1))) {
		if (!windows(&a->ch[0]))
			return 0;
		struct channel *l = &a->ch[0], *r = &a->ch[1];
		r->seq = l->seq;
		r->shape = l->shape;
		r->bands = l->bands;
		r->groups = l->groups;
		memcpy(r->group, l->group, sizeof(l->group));
		int how = (int)get(2);
		a->stated = how == 1;
		for (int i = 0; how && i < a->ch[0].groups * a->ch[0].bands; i++)
			a->common[i] = how == 2 || get(1);
		if (how == 3)
			return 0;
	}
	if (!channel(0, common) || (channels == 2 && !channel(1, common)))
		return 0;
	if (common)
		combine();
	return 1;
}

/* A description of more than two channels, or of odd arrangements: only skipped */
static void arrangement(void)
{
	get(10);
	int n = 0;
	for (int i = 0; i < 3; i++) /* front, side, back: 5 bits each */
		n += 5 * (int)get(4);
	n += 4 * (int)get(2);
	n += 4 * (int)get(3);
	n += 5 * (int)get(4);
	for (int i = 0; i < 3; i++)
		if (get(1))
			get(i < 2 ? 4 : 3);
	a->bit = (a->bit + (uint32_t)n + 7) & ~7u;
	uint32_t text = a->bit < a->end ? get(8) : 0;
	a->bit += 8 * text;
}

uint32_t aac_block(int16_t *to, uint32_t bytes)
{
	int channels = 0;
	a->bit = 0;
	a->end = bytes * 8;
	for (uint32_t kind; (kind = get(3)) != 7;) {
		uint32_t n;
		if (a->bit > a->end)
			return 0;
		switch (kind) {
		case 0: /* a channel, */
		case 1: /* a pair */
			if (channels || !element((int)kind + 1))
				return 0;
			channels = (int)kind + 1;
			break;
		case 4: /* other data */
			get(4);
			kind = get(1);
			n = get(8);
			if (n == 255)
				n += get(8);
			if (kind)
				a->bit = (a->bit + 7) & ~7u;
			a->bit += 8 * n;
			break;
		case 5:
			arrangement();
			break;
		case 6: /* filling, or the high tones of HE-AAC */
			n = get(4);
			if (n == 15)
				n += get(8) - 1;
			a->bit += 8 * n;
			break;
		default:
			return 0;
		}
		if (a->bit > a->end)
			return 0;
	}
	if (!channels || a->bit > a->end)
		return 0;
	if (channels != (int)song.channels)
		aac_silence();
	song.channels = (uint32_t)channels;
	for (int c = 0; c < channels; c++)
		sound(c, to + c, channels);
	return (a->bit + 7) >> 3;
}

/* ---------- .aac: a header before every block ---------- */

#define HEAD 7

/* the length of the block with a header at p, 0 = there is none */
static uint32_t head(const uint8_t *p)
{
	int channels = (p[2] & 1) << 2 | p[3] >> 6;
	uint32_t n = (p[3] & 3u) << 11 | (uint32_t)p[4] << 3 | p[5] >> 5;
	return p[0] == 0xff && (p[1] & 0xf6) == 0xf0 && p[2] >> 6 == 1 && aac_hz(p[2] >> 2 & 15) && channels < 3 && !(p[6] & 3) && n > HEAD + 2 && n <= AAC_MOST + HEAD + 2 ? n : 0;
}

/* The same, only if another follows or the file ends: these bytes come up by chance too */
static uint32_t sure(const uint8_t *p, uint32_t left, int end)
{
	uint32_t n = left < HEAD ? 0 : head(p);
	return n && (n + HEAD <= left ? head(p + n) && !((p[2] ^ p[n + 2]) & 0xfd) : end && n <= left) ? n : 0;
}

/* The average length of a block, from some in eight places. 0 = there are none */
ONCE static uint32_t average(void)
{
	uint32_t sum = 0, count = 0, k, n;
	UINT br;
	for (uint32_t i = 0; i < 8; i++) {
		if (f_lseek(&song_file, song.start + (song.end - song.start) / 8 * i) != FR_OK || f_read(&song_file, song_in, INBUF / 2, &br) != FR_OK)
			return 0;
		for (k = 0; k < br; k += n ? n : 1)
			if ((n = sure(song_in + k, br - k, 0))) {
				sum += n;
				count++;
				song.hz = aac_hz(song_in[k + 2] >> 2 & 15);
				a->rate = song_in[k + 2] >> 2 & 15;
			}
	}
	return count ? sum / count : 0;
}

ONCE static int adts_open(void)
{
	tag_id3();
	song.start = (uint32_t)f_tell(&song_file);
	song.end = (uint32_t)f_size(&song_file);
	song.channels = 2;
	uint32_t n = average();
	if (!n)
		return 0;
	aac_begin(a->rate);
	song.kbps = n * song.hz / (AAC_BLOCK * 125);
	player_total_secs = (uint32_t)((uint64_t)(song.end - song.start) * AAC_BLOCK / n / song.hz);
	halve_open();
	return 1;
}

static int aac_whole(void) { return sure(song_in + song.at, song.fill, song.pos >= song.end) != 0; }

static int aac_frame(int16_t *to)
{
	uint32_t n;
	while (!(n = sure(song_in + song.at, song.fill, song.pos >= song.end))) {
		if (song.fill < HEAD || (song.pos < song.end && head(song_in + song.at) + HEAD > song.fill)) /* perhaps, with more of it */
			return 0;
		song_used(1);
	}
	const uint8_t *p = song_in + song.at;
	uint32_t h = p[1] & 1 ? HEAD : HEAD + 2;
	int ok = (p[2] >> 2 & 15) == a->rate;
	song_used(h);
	ok = ok && aac_block(to, n - h);
	song_used(n - h);
	return ok ? (int)halve(to, AAC_BLOCK) : 0;
}

static uint32_t aac_find(uint32_t s)
{
	aac_silence();
	return song.start + (uint32_t)((uint64_t)(song.end - song.start) * s / player_total_secs);
}

int aac_spare(struct spare *s)
{
	s[0] = (struct spare){ (uint8_t *)(a + 1), CODEC_MEM - sizeof(*a) };
	s[1] = (struct spare)BEHIND(aac_end, 6000);
	return 2;
}

const struct codec codec_aac = { 1500, adts_open, aac_whole, aac_frame, aac_find, 0, 0, aac_spare };
