/* MP3 out of samples (ISO/IEC 11172-3 and 13818-3, Layer III), a granule at a time:
 *
 * 1. 32 filters divide the sound into 32 bands, and a cosine transform each of these into 18: 576 lines for 576 samples.
 * 2. What is loud hides what is quiet beside it: judge() works out how much noise nobody would hear in each band.
 * 3. The lines are rounded so that the noise is spread like that, all of them finer or coarser together until the bits suffice.
 * 4. The numbers are written with the code words of the standard. What an easy moment leaves over goes to a difficult one.
 *
 * It works with + - * / and roots only, so that the computer makes the same file of the same samples (-ffp-contract=off). */
#include <string.h>
#include "mp3enc.h"
#include "mp3enc_tab.h"

#define LINES ENC_LINES
#define INLINE static inline __attribute__((always_inline)) /* a part of one other function: as small as if it stood there */
enum { LONG, BEFORE, SHORT, AFTER }; /* blocks: the second leads over to short ones, the last back from them */

static inline float root(float x) { return __builtin_sqrtf(x); }
static inline float size(float x) { return __builtin_fabsf(x); }

/* ---- 1. the lines */

/* cos(m * pi / 72) for m = 1, 3 to 35: the falling half of the window, and the factors of the transform */
static const float turns[18] = { .99904822f, .99144486f, .97629601f, .95371695f, .92387953f, .88701083f, .84339145f, .79335334f, .73727734f,
	.67559021f, .60876143f, .53729961f, .46174861f, .38268343f, .30070580f, .21643961f, .13052619f, .04361939f };
/* The falling half where short blocks follow. Mirrored, both of them are the rising half */
static const float brief[18] = { 1, 1, 1, 1, 1, 1, .99144486f, .92387953f, .79335334f, .60876143f, .38268343f, .13052619f };
/* 2 * cos(m * pi / 36) for m = 1, 3 to 17 */
static const float twice[9] = { 1.99238940f, 1.93185165f, 1.81261557f, 1.63830409f, 1.41421356f, 1.14715287f, .84523652f, .51763809f, .17431149f };
/* .5 / cos(m * pi / 2n) for m = 1, 3 to n - 1, and n = 4, 8, 16, 32 */
static const float halves[30] = { .54119610f, 1.30656296f, .50979558f, .60134489f, .89997622f, 2.56291545f, .50241929f, .52249861f,
	.56694403f, .64682178f, .78815462f, 1.06067769f, 1.72244710f, 5.10114862f, .50060300f, .50547096f, .51544731f, .53104259f, .55310390f,
	.58293497f, .62250412f, .67480834f, .74453627f, .83934965f, .97256824f, 1.16943993f, 1.48416462f, 2.05778101f, 3.40760842f, 10.19000812f };

/* x[i] becomes the sum of x[m] * cos((2i + 1) * m * pi / 2n), by way of two of half the length (Lee 1984). w: room for n */
static void turn(float *x, int n, float *w)
{
	const float *by = halves + n / 2 - 2;
	int half = n / 2;
	if (n == 4) {
		float p = x[2] * .70710678f, q = (x[1] + x[3]) * .70710678f, s = x[0] + p, d = x[0] - p, u = (x[1] + q) * by[0], v = (x[1] - q) * by[1];
		x[0] = s + u, x[1] = d + v, x[2] = d - v, x[3] = s - u;
		return;
	}
	w[0] = x[0], w[half] = x[1];
	for (int i = 1; i < half; i++)
		w[i] = x[2 * i], w[half + i] = x[2 * i + 1] + x[2 * i - 1];
	turn(w, half, x);
	turn(w + half, half, x);
	for (int i = 0; i < half; i++) {
		float v = w[half + i] * by[i];
		x[i] = w[i] + v, x[n - 1 - i] = w[i] - v;
	}
}

/* 8 of the 512 samples, 64 apart, through the window: that is the same from both ends, and its sign changes every 64 */
static float eight(const int16_t *x, int k)
{
	const int16_t *a = x + 511 - k, *b = x + 63 - k, *w = window + k, *v = window + 64 - k;
	return (float)(a[0] * w[0] - b[0] * v[0] - a[-64] * w[64] + b[64] * v[64] + a[-128] * w[128] - b[128] * v[128] - a[-192] * w[192] + b[192] * v[192]);
}

static void filters(const int16_t *x, float *t) /* from 512 samples, the oldest first, one value for each band. t: room for 64 */
{
	t[0] = eight(x, 16);
	t[16] = eight(x, 32) + eight(x, 0);
	for (int m = 1; m < 16; m++) {
		t[m] = eight(x, 16 + m) + eight(x, 16 - m);
		t[32 - m] = eight(x, 48 - m) - eight(x, 48 + m);
	}
	turn(t, 32, t + 32);
}

static void nine(const float *x, float *y) /* y[2k] = the sum of x[n] * cos((2n + 1) * k * pi / 18), k = 0 to 8 */
{
	float a = x[0] + x[8], b = x[1] + x[7], c = x[2] + x[6], d = x[3] + x[5], h = b * .5f - x[4];
	y[0] = a + b + c + d + x[4];
	y[4] = .93969262f * a + h - .17364818f * c - .76604444f * d;
	y[8] = .76604444f * a - h - .93969262f * c + .17364818f * d;
	y[12] = (a + c + d) * .5f - b - x[4];
	y[16] = .17364818f * a - h + .76604444f * c - .93969262f * d;
	a = x[0] - x[8], b = (x[1] - x[7]) * .86602540f, c = x[2] - x[6], d = x[3] - x[5];
	y[2] = .98480775f * a + b + .64278761f * c + .34202014f * d;
	y[6] = (a - c - d) * .86602540f;
	y[10] = .64278761f * a - b - .34202014f * c + .98480775f * d;
	y[14] = .34202014f * a - b + .98480775f * c - .64278761f * d;
}

/* The 18 values of the last time and the 18 of now become 18 lines, in place of the former. The window folds them to 18, and what is
 * left is the sum of v[n] * cos((2n + 1) * (2i + 1) * pi / 72): twice nine() with other factors before it, and differences behind */
static void long_lines(float *was, const float *is, const float *rise, const float *fall)
{
	float v[18], s[9], d[9];
	for (int n = 0; n < 9; n++) {
		v[n] = -2 * turns[n] * (fall[8 - n] * is[8 - n] + fall[9 + n] * is[9 + n]);
		v[n + 9] = 2 * turns[n + 9] * (rise[17 - n] * was[n] - rise[n] * was[17 - n]);
	}
	for (int n = 0; n < 9; n++) {
		s[n] = v[n] + v[17 - n];
		d[n] = (v[n] - v[17 - n]) * twice[n];
	}
	nine(s, was);
	nine(d, was + 1);
	was[1] *= .5f;
	for (int i = 3; i < 18; i += 2)
		was[i] -= was[i - 2];
	was[0] *= .5f;
	for (int i = 1; i < 18; i++)
		was[i] -= was[i - 1];
}

/* Three times six lines from twelve values each, for what begins suddenly: noise before that would be heard. They stand in turn */
static void short_lines(float *was, const float *is)
{
	float z[24], u[6];
	memcpy(z, was + 6, 48);
	memcpy(z + 12, is, 48);
	for (int w = 0; w < 3; w++) {
		const float *y = z + 6 * w;
		for (int n = 0; n < 3; n++) {
			u[n] = -turns[7 - 3 * n] * y[8 - n] - turns[10 + 3 * n] * y[9 + n];
			u[n + 3] = turns[16 - 3 * n] * y[n] - turns[1 + 3 * n] * y[5 - n];
		}
		for (int i = 0; i < 6; i++) {
			float sum = 0;
			for (int n = 0; n < 6; n++) {
				int m = 3 * (2 * n + 1) * (2 * i + 1) % 144; /* odd */
				m = m > 72 ? 144 - m : m;
				sum += u[n] * (m < 36 ? turns[m / 2] : -turns[(71 - m) / 2]);
			}
			was[3 * i + w] = 3 * sum;
		}
	}
}

/* The lines of each band, for 24 and 48 kHz: of long blocks, and of one of three short ones. For the uppermost there is no scale
 * factor. It is left out: that is what lies above 11 or 16 kHz */
static const uint8_t wide[2][2][21] = {
	{ { 6, 6, 6, 6, 6, 6, 8, 10, 12, 14, 16, 18, 22, 26, 32, 38, 46, 54, 62, 70, 76 },
		{ 4, 4, 4, 4, 4, 4, 6, 6, 6, 8, 10, 12, 16, 18, 22, 28, 34, 40, 46, 54, 54 } },
	{ { 4, 4, 4, 6, 8, 10, 12, 14, 18, 24, 32, 44 }, { 4, 4, 4, 4, 6, 6, 10, 12, 14, 16, 20, 26 } } };

static int edges(struct enc *e) /* returns how many bands there are */
{
	int at = 0, n = 0, threes = e->type == SHORT;
	for (int b = 0; b < (threes ? 12 : 21); b++)
		for (int w = 0; w < (threes ? 3 : 1); w++, at += wide[threes][e->granules - 1][b])
			e->edge[n++] = (uint16_t)at;
	e->edge[n] = (uint16_t)at;
	return n;
}

#define UNIT (75038.f / 32767 / 65536 / 32 / 32768 / 9) /* then a decoder makes of it what it was */

/* One channel through the filters. Does something begin in it? As those need a while, there is time to lead over to short blocks */
static int divide(struct enc *e, struct enc_channel *c, const int16_t *pcm)
{
	float (*is)[18] = (void *)c->lines[!e->odd], t[64];
	int16_t *x = e->work;
	int found = 0;
	memcpy(x, c->past, sizeof(c->past));
	for (int i = 0; i < LINES; i++)
		x[480 + i] = pcm ? pcm[i * e->channels] : 0;
	memcpy(c->past, x + LINES, sizeof(c->past));
	for (int s = 0; s < 18; s++) {
		filters(x + 32 * s, t);
		for (int k = 0; k < 32; k++)
			is[k][s] = s & k & 1 ? -t[k] * UNIT : t[k] * UNIT;
	}
	x += 480;
	for (int i = 0; i < LINES; ) {
		float sum = 0;
		do {
			float d = (float)(x[i] - x[i - 1]);
			sum += d * d;
		} while (++i % 64);
		found |= sum > 8 * c->calm + 25600;
		c->calm += (sum - c->calm) * .1f;
	}
	return found;
}

static void transform(struct enc *e, struct enc_channel *c)
{
	/* what the filters let through from the band beside: cs and ca of the standard */
	static const float mine[8] = { .85749293f, .88174200f, .94962865f, .98331459f, .99551782f, .99916056f, .99989920f, .99999316f },
		other[8] = { -.51449576f, -.47173197f, -.31337745f, -.18191320f, -.09457419f, -.04096558f, -.01419857f, -.00369997f };
	float *x = c->lines[e->odd], *y = (float *)e->work;
	const float *is = c->lines[!e->odd];
	if (e->type == SHORT) {
		for (int k = 0; k < LINES; k += 18)
			short_lines(x + k, is + k);
		for (int b = 0; b < 36; b += 3) { /* for each band all lines of the first block, then those of the second and of the third */
			int from = e->edge[b], n = e->edge[b + 1] - from;
			for (int i = 0; i < 3 * n; i++)
				y[i % 3 * n + i / 3] = x[from + i];
			memcpy(x + from, y, (size_t)(3 * n) * sizeof(float));
		}
		return;
	}
	for (int k = 0; k < LINES; k += 18)
		long_lines(x + k, is + k, e->type == AFTER ? brief : turns, e->type == BEFORE ? brief : turns);
	for (int k = 18; k < LINES; k += 18)
		for (int i = 0; i < 8; i++) {
			float below = x[k - 1 - i], above = x[k + i];
			x[k - 1 - i] = below * mine[i] + above * other[i];
			x[k + i] = above * mine[i] - below * other[i];
		}
}

/* ---- 2. how much noise would nobody hear? */

static float log_2(float v) /* to .01 */
{
	union { float f; uint32_t n; } u = { v };
	int e = (int)(u.n >> 23) - 127;
	u.n = (u.n & 0x7fffff) | 0x3f800000;
	return (float)e + (2 - u.f * .33333333f) * u.f - 1.6666667f;
}

static float exp_16(int n) /* 2 to the power of n / 16 */
{
	static const float steps[16] = { 1, 1.04427378f, 1.09050773f, 1.13878863f, 1.18920712f, 1.24185781f, 1.29683955f, 1.35425555f,
		1.41421356f, 1.47682615f, 1.54221083f, 1.61049033f, 1.68179283f, 1.75625216f, 1.83400809f, 1.91520656f };
	union { float f; uint32_t n; } u = { steps[n & 15] };
	u.n += (uint32_t)(n >> 4) << 23;
	return u.f;
}

/* The scale factors have the same number of bits within a group of bands. MPEG-1: two groups, and not every pair of numbers */
static const uint8_t pairs[16] = { 0x00, 0x01, 0x02, 0x03, 0x30, 0x11, 0x12, 0x13, 0x21, 0x22, 0x23, 0x31, 0x32, 0x33, 0x42, 0x43 };

static int group(const struct enc *e, int b)
{
	if (e->type == SHORT)
		return e->granules == 1 ? b / 9 : b / 18;
	return e->granules == 2 ? b > 10 : b < 6 ? 0 : 1 + (b - 6) / 5;
}

static int bits_of(const struct enc *e, const struct enc_side *s, int g)
{
	if (e->granules == 2)
		return g ? pairs[s->press] & 15 : pairs[s->press] >> 4;
	return g == 0 ? (s->press >> 4) / 5 : g == 1 ? (s->press >> 4) % 5 : g == 2 ? s->press >> 2 & 3 : s->press & 3;
}

static inline int apart(const struct enc *e) { return e->type == SHORT ? 3 : 1; }   /* so many bands further the same block goes on */
static inline int lower(const struct enc *e) { return e->type == SHORT ? 18 : 11; } /* so many bands are low ones, with room for larger scale factors */

/* How much noise each band hides, to c->mask, its energy, and the sum of the roots of its lines. From here on there are not the lines any
 * more, but their sizes to the power of 3/4: these are what is rounded */
INLINE void hides(const struct enc *e, struct enc_channel *c, int bands, float *energy, float *roots)
{
	float *x = c->lines[e->odd];
	int next = apart(e), half = lower(e);
	for (int b = 0; b < bands; b++) {
		float all = 1e-20f, sum = 1e-10f, top = 0, n = (float)(e->edge[b + 1] - e->edge[b]);
		for (int i = e->edge[b]; i < e->edge[b + 1]; i++) {
			float v = x[i], r = root(size(v)), p = r * root(r);
			all += v * v;
			sum += r;
			top = p > top ? p : top;
			x[i] = v < 0 ? -p : p;
		}
		energy[b] = all, roots[b] = sum, c->top[b] = top;
		/* A tone hides less than a noise, whose lines are all alike. Low notes hide little, and high ones much: in dB */
		float tone = -1.1f - log_2(sum * sum * sum * sum / (n * n * n * all) + 1e-9f), db = 9 + 3 * (tone > 0 ? tone : 0);
		db += (float)(half - b) * (b < half ? 2 : 1.1f) / (float)next;
		db = db < 3 ? 3 : db > 28 ? 28 : db;
		c->mask[b] = all * exp_16((int)(db * -5.315f));
	}
	/* It also hides what is higher, and a little of what is lower */
	for (int b = next; b < bands; b++)
		if (c->mask[b] < c->mask[b - next] * .1f) c->mask[b] = c->mask[b - next] * .1f;
	for (int b = bands - next - 1; b >= 0; b--)
		if (c->mask[b] < c->mask[b + next] * .02f) c->mask[b] = c->mask[b + next] * .02f;
}

/* The scale factors: how much finer than the coarsest each band is, in steps of two, or all of them in steps of four. need: how coarse a band may be,
 * most: the coarsest of them */
INLINE void scale(const struct enc *e, struct enc_channel *c, struct enc_side *s, int bands, const float *need, float most)
{
	int size[4] = { 0 }, high[2] = { 0 }, half = lower(e);
	for (int b = 0; b < bands; b++) {
		int f = need[b] < -999 ? 0 : (int)((most - need[b]) * .5f + .5f);
		c->factor[b] = (uint8_t)(f < 60 ? f : 60);
		if (c->factor[b] > high[b >= half]) high[b >= half] = c->factor[b];
	}
	s->scale = high[0] > 15 || high[1] > 7;
	for (int b = 0; b < bands; b++) {
		int f = (c->factor[b] + s->scale) >> s->scale, limit = b < half ? 15 : 7;
		if (b == 18 && e->type != SHORT && e->granules == 1)
			f = c->factor[17]; /* some decoders have the border between these two at another line */
		c->factor[b] = (uint8_t)(f < limit ? f : limit);
		while (c->factor[b] >> size[group(e, b)]) size[group(e, b)]++;
	}
	if (e->granules == 1)
		s->press = (uint16_t)((5 * size[0] + size[1]) << 4 | size[2] << 2 | size[3]);
	else
		for (int i = 0, least = 99; i < 16; i++) {
			int a = pairs[i] >> 4, z = pairs[i] & 15;
			if (a >= size[0] && z >= size[1] && 11 * a + 10 * z < least) least = 11 * a + 10 * z, s->press = (uint16_t)i;
		}
	s->bits = 0;
	for (int b = 0; b < bands; b++)
		s->bits = (uint16_t)(s->bits + bits_of(e, s, group(e, b)));
}

/* How finely is each band to be rounded, so that nobody hears the noise of that? And how many bits does it ask for, more or less? */
static void judge(struct enc *e, struct enc_channel *c, struct enc_side *s, int bands)
{
	float energy[ENC_BANDS], roots[ENC_BANDS], need[ENC_BANDS], most = -1000;
	int next = apart(e);
	hides(e, c, bands, energy, roots);
	c->asks = 0;
	for (int b = 0; b < bands; b++) {
		float m = c->mask[b], n = (float)(e->edge[b + 1] - e->edge[b]);
		if (e->middle && c != e->of) { /* what the sides have in common hides what they have not, but less so in the bass */
			int less = 53 - 10 * b / next;
			float in = energy[b] * exp_16(less > 0 ? -less : 0);
			if (in > e->of->mask[b]) in = e->of->mask[b];
			if (m < in) m = c->mask[b] = in;
		}
		if (next == 1) { /* not much more than a moment ago: that noise would begin before the sound that hides it */
			if (m > c->hid[b] * 8) m = c->hid[b] * 8;
			c->hid[b] = c->mask[b];
		}
		if (m < 3e-10f * n) m = 3e-10f * n; /* nobody hears that at all */
		need[b] = -1000;
		if (energy[b] > m) {
			c->asks += n * .5f * log_2(1 + energy[b] / m);
			/* rounded to steps of 2 ^ (3g / 16) they get a noise of 4/27 * 2 ^ (3g / 8) * the sum of the roots */
			need[b] = 8.f / 3 * log_2(6.75f * m / roots[b]);
			if (need[b] > most) most = need[b];
		}
	}
	if (next == 3)
		for (int b = 0; b < 21; b++)
			c->hid[b] = 1e20f;
	if (most < -200) /* silence */
		most = 0;
	scale(e, c, s, bands, need, most);
	s->gain = (uint8_t)(most > 40 ? 250 : 10 + (int)(most + 200.5f));
}

/* ---- 3. numbers that take no more than so many bits */

static const uint8_t further[16] = { 1, 2, 3, 4, 6, 8, 10, 13, 4, 5, 6, 7, 8, 9, 11, 13 }; /* bits behind a 15, in tables 16 to 31 */
static const uint8_t sides[16] = { 0, 2, 3, 3, 0, 4, 4, 6, 6, 6, 8, 8, 8, 16, 0, 16 };     /* so many numbers know the others */

static int book(int t) { return t < 16 ? book_at[t] : t < 24 ? BOOK_16 : BOOK_24; }

static int cost(int t, const int16_t *q, int n)
{
	const uint8_t *len = lengths + book(t);
	int side = t < 16 ? sides[t] : 16, more = t < 16 ? 0 : further[t - 16], sum = 0;
	for (const int16_t *end = q + n; q < end; q += 2) {
		int a = q[0], b = q[1];
		if (more) {
			if (a > 14) a = 15, sum += more;
			if (b > 14) b = 15, sum += more;
		}
		sum += len[a * side + b];
	}
	return sum;
}

static int choose(const int16_t *q, int n, uint8_t *table) /* the table with which they are shortest */
{
	static const uint8_t first[16] = { 0, 1, 2, 5, 7, 7, 10, 10, 13, 13, 13, 13, 13, 13, 13, 13 },
		last[16] = { 0, 1, 3, 6, 9, 9, 12, 12, 15, 15, 15, 15, 15, 15, 15, 15 };
	int max = 0, least = 1 << 20;
	*table = 0;
	for (int i = 0; i < n; i++)
		max = q[i] > max ? q[i] : max;
	if (!max)
		return 0;
	for (int k = max < 16 ? first[max] : 16; k <= (max < 16 ? last[max] : 24); k += max < 16 ? 1 : 8) {
		int t = k;
		if (t == 14)
			continue;
		while (max > 15 && t % 8 < 7 && (max - 15) >> further[t - 16]) t++;
		int bits = cost(t, q, n);
		if (bits < least) least = bits, *table = (uint8_t)t;
	}
	return least;
}

/* The large numbers have three regions with a table each. In a table for larger ones than its own a band takes about so much more */
static void regions(const struct enc *e, struct enc_side *s, const uint8_t *class, int big)
{
	static const uint8_t more[8] = { 0, 0, 2, 4, 6, 8, 11, 15 };
	uint8_t tail[23] = { 0 };
	int n = 0, least = 1 << 20;
	while (e->edge[n] < big) n++;
	for (int b = n - 1; b >= 0; b--)
		tail[b] = class[b] > tail[b + 1] ? class[b] : tail[b + 1];
	for (int one = 1, a = 0; one <= 16 && one <= n; one++) {
		a = class[one - 1] > a ? class[one - 1] : a;
		for (int two = one + 1, b = 0; two <= one + 8 && two < 21; two++) {
			int upto = two < n ? e->edge[two] : big, all;
			b = two <= n && class[two - 1] > b ? class[two - 1] : b;
			all = e->edge[one] * more[a] + (upto - e->edge[one]) * more[b] + (big - upto) * more[tail[two < n ? two : n]];
			if (all < least && !(two == 18 && e->granules == 1)) /* see judge() */
				least = all, s->region[0] = (uint8_t)(one - 1), s->region[1] = (uint8_t)(two - one - 1);
		}
	}
}

/* Where the second and the third region begin */
static void borders(const struct enc *e, const struct enc_side *s, int at[2])
{
	int big = 2 * s->big;
	at[0] = s->type == SHORT ? 36 : e->edge[s->type ? 8 : s->region[0] + 1];
	at[1] = s->type ? big : e->edge[s->region[0] + s->region[1] + 2];
	at[0] = at[0] < big ? at[0] : big;
	at[1] = at[1] < big ? at[1] : big;
}

/* Rounds the lines and counts their bits. Large numbers go in pairs, and behind them those of 0 and 1 in fours, up to the last 1 */
static int count(struct enc *e, const struct enc_channel *c, struct enc_side *s, int gain, int bands)
{
	static const uint8_t classes[16] = { 0, 1, 2, 3, 4, 4, 5, 5, 6, 6, 6, 6, 6, 6, 6, 6 };
	const float *x = c->lines[e->odd];
	int16_t *q = e->work;
	uint8_t class[ENC_BANDS];
	int end = 0, big, sum[2] = { 0 }, at[2], some = 1;
	memset(q, 0, LINES * 2);
	for (int b = 0; b < bands; b++) {
		float by = exp_16(-3 * (gain - 210) + 6 * (c->factor[b] << s->scale)), top = c->top[b] * by + .4054f;
		if (top > 8100)
			return 1 << 20;
		class[b] = top < 16 ? classes[(int)top] : 7;
		if (top < 1)
			continue;
		end = e->edge[b + 1];
		for (int i = e->edge[b]; i < end; i++) {
			q[i] = (int16_t)(size(x[i]) * by + .4054f);
			some += q[i] > 0;
		}
	}
	s->gain = (uint8_t)gain;
	e->some = some;
	while (end && !(q[end - 1] | q[end - 2])) end -= 2;
	for (big = end; big > 3 && (q[big - 1] | q[big - 2] | q[big - 3] | q[big - 4]) < 2; big -= 4) {
		int v = q[big - 4] * 8 + q[big - 3] * 4 + q[big - 2] * 2 + q[big - 1];
		sum[0] += quad_lengths[0][v], sum[1] += quad_lengths[1][v];
	}
	s->big = (uint16_t)(big / 2);
	s->quads = sum[1] < sum[0];
	if (!s->type)
		regions(e, s, class, big);
	borders(e, s, at);
	return sum[s->quads] + choose(q, at[0], &s->table[0]) + choose(q + at[0], at[1] - at[0], &s->table[1]) + choose(q + at[1], big - at[1], &s->table[2]);
}

/* Finds the gain with which they take no more than so many bits, and nearly as many. The last ones say about where it is. A step makes each line
 * that is not 0 shorter by 3/16 of a bit, and more of them 0. If that has not led there after four guesses, the sound changes wildly: then it
 * goes in larger steps until it is beyond, and halves what lies between. So it is at most twelve times, and mostly two or three */
static int search(struct enc *e, struct enc_channel *c, struct enc_side *s, int budget, int bands)
{
	int wanted = s->gain, low = 0, high = 256, gain = wanted + c->over, bits;
	for (int b = 0; b < bands; b++) { /* there is no code word for more than 8206 */
		int least = 210 + (int)((float)(2 * (c->factor[b] << s->scale)) - 16.f / 3 * log_2(8000 / (c->top[b] + 1e-20f)));
		low = least > low ? least : low;
	}
	budget -= s->bits;
	for (int tries = 1;; tries++) {
		gain = gain <= low ? low + 1 : gain >= high ? high - 1 : gain;
		bits = count(e, c, s, gain, bands);
		if (bits > budget) low = gain; else high = gain;
		if (high - low < 2 || (bits <= budget && bits > budget - budget / 16))
			break;
		int step = (bits - budget) * 3 / e->some;
		step = step ? step : bits > budget ? 1 : -1;
		gain = tries > 4 && high < 256 ? (low + high) / 2 : gain + step * (tries > 3 ? tries - 2 : 1);
	}
	if (gain != high && high < 256)
		bits = count(e, c, s, gain = high, bands);
	c->over = gain - wanted;
	return s->bits = (uint16_t)(s->bits + bits);
}

/* ---- 4. bits */

static void put(struct enc *e, uint32_t v, int n) /* up to 24. The headers of the frames are left out: they are written last */
{
	e->bits.word = e->bits.word << n | v;
	for (e->bits.have += n; e->bits.have >= 8; ) {
		if (e->bits.to == e->bits.stop) {
			e->bits.to += e->head;
			e->bits.stop += e->frame;
		}
		e->bits.have -= 8;
		*e->bits.to++ = (uint8_t)(e->bits.word >> e->bits.have);
	}
}

static void put_pairs(struct enc *e, int t, const int16_t *q, const float *x, int n)
{
	int side = t < 16 ? sides[t] : 16, more = t < 16 ? 0 : further[t - 16], at = book(t);
	for (int i = 0; t && i < n; i += 2) {
		int a = q[i], b = q[i + 1], w = at + (more && a > 15 ? 15 : a) * side + (more && b > 15 ? 15 : b);
		put(e, words[w], lengths[w] - (a > 0) - (b > 0));
		if (more && a > 14) put(e, (uint32_t)(a - 15), more);
		if (a) put(e, x[i] < 0, 1);
		if (more && b > 14) put(e, (uint32_t)(b - 15), more);
		if (b) put(e, x[i + 1] < 0, 1);
	}
}

static void put_lines(struct enc *e, const struct enc_channel *c, const struct enc_side *s, int bands)
{
	const int16_t *q = e->work;
	const float *x = c->lines[e->odd];
	int at[2], big = 2 * s->big, end = e->edge[bands];
	for (int b = 0; b < bands; b++)
		put(e, c->factor[b], bits_of(e, s, group(e, b)));
	borders(e, s, at);
	put_pairs(e, s->table[0], q, x, at[0]);
	put_pairs(e, s->table[1], q + at[0], x + at[0], at[1] - at[0]);
	put_pairs(e, s->table[2], q + at[1], x + at[1], big - at[1]);
	while (end > big && !q[end - 1]) end--;
	for (int i = big; i < end; i += 4) {
		uint32_t v = 0, signs = 0, k = 0;
		for (int j = i; j < i + 4; j++) {
			v = v * 2 + (uint32_t)q[j];
			if (q[j]) signs = signs * 2 + (x[j] < 0), k++;
		}
		put(e, (uint32_t)quad_words[s->quads][v] << k | signs, quad_lengths[s->quads][v]);
	}
}

static uint32_t second_half(const struct enc *e) /* of the four bytes with which each frame begins */
{
	return (uint32_t)(e->rate << 12 | 1 << 10 | (e->channels == 1 ? 3 : 1) << 6 | (e->middle ? 2 : 0) << 4 | 4);
}

static void put_header(struct enc *e)
{
	__typeof__(e->bits) data = e->bits;
	int two = e->granules == 2, ch = e->channels;
	e->bits.to = e->out + e->at, e->bits.stop = 0, e->bits.have = 0;
	put(e, two ? 0xfffb : 0xfff3, 16);
	put(e, second_half(e), 16);
	put(e, (uint32_t)e->begin, two ? 9 : 8);
	put(e, 0, two ? ch == 1 ? 9 : 11 : ch);
	for (int i = 0; i < e->granules * ch; i++) {
		const struct enc_side *s = &e->of[i % ch].side[i / ch];
		put(e, s->bits, 12);
		put(e, (uint32_t)(s->big << 8 | s->gain), 17);
		put(e, s->press, two ? 4 : 9);
		put(e, s->type > 0, 1);
		if (s->type)
			put(e, (uint32_t)(s->type << 1), 3), put(e, (uint32_t)(s->table[0] << 14 | s->table[1] << 9), 19);
		else
			put(e, (uint32_t)(s->table[0] << 17 | s->table[1] << 12 | s->table[2] << 7 | s->region[0] << 3 | s->region[1]), 22);
		put(e, (uint32_t)(s->scale << 1 | s->quads), two ? 3 : 2);
	}
	e->bits = data;
}

/* ---- what others call */

int enc_open(struct enc *e, int hz, int channels, int kbps)
{
	static const uint8_t rates[2][14] = { { 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160 },
		{ 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224 } };
	int two = hz > 24000, i = 0;
	memset(e, 0, ENC_BYTES((size_t)channels));
	while (rates[two][i] != kbps)
		if (++i == 14)
			return 0;
	e->hz = hz, e->channels = channels, e->granules = 1 + two, e->rate = i + 1;
	e->frame = (two ? 144 : 72) * 1000 * kbps / hz;
	e->head = 4 + (two ? channels == 1 ? 17 : 32 : channels == 1 ? 9 : 17);
	e->most = two ? 511 : 255;
	e->bits.to = e->bits.stop = e->out;
	return 1;
}

int enc_add(struct enc *e, const int16_t *pcm)
{
	int ch = e->channels, soon = 0, mean = (e->frame - e->head) * 8 / e->granules, taken = 0;
	float all = 0;
	for (int k = 0; k < ch; k++)
		soon |= divide(e, &e->of[k], pcm ? pcm + k : 0);
	e->type = soon ? e->type == BEFORE || e->type == SHORT ? SHORT : BEFORE : e->type == BEFORE ? SHORT : e->type == SHORT ? AFTER : LONG;
	int bands = edges(e);
	for (int k = 0; k < ch; k++)
		transform(e, &e->of[k]);
	if (ch == 2) { /* the sides are alike? Then what they have in common and what they have not takes less, for the whole frame */
		float *l = e->of[0].lines[e->odd], *r = e->of[1].lines[e->odd], sum = 0, dif = 0;
		for (int i = 0; i < LINES && !e->second; i++)
			sum += (l[i] + r[i]) * (l[i] + r[i]), dif += (l[i] - r[i]) * (l[i] - r[i]);
		if (!e->second)
			e->middle = dif < sum * .5f;
		for (int i = 0; i < LINES && e->middle; i++) {
			float a = l[i] * .70710678f, b = r[i] * .70710678f;
			l[i] = a + b, r[i] = a - b;
		}
	}
	for (int k = 0; k < ch; k++) {
		struct enc_side *s = &e->of[k].side[e->second];
		memset(s, 0, sizeof(*s));
		s->type = e->type;
		judge(e, &e->of[k], s, bands);
		all += e->of[k].asks + 20;
	}
	/* what asks for more than usual gets more, as long as something has been saved, which is kept at five eighths of what can be */
	if (e->usual == 0)
		e->usual = all;
	int want = (int)((float)mean * (.65f + .35f * all / e->usual)) + (e->saved - e->most * 5) / 4;
	int room = e->saved + (e->granules == 2 && !e->second ? mean * 5 / 4 : mean), least = e->saved + mean - e->most * 8;
	e->usual += (all - e->usual) * .02f;
	want = want < mean / 3 ? mean / 3 : want;
	want = want < least ? least : want;
	want = want > room ? room : want;
	for (int k = 0; k < ch; k++) {
		struct enc_channel *c = &e->of[k];
		struct enc_side *s = &c->side[e->second];
		int budget = k ? want - taken : (int)((float)want * ((c->asks + 20) / all));
		taken += search(e, c, s, budget < 4095 ? budget : 4095, bands);
		put_lines(e, c, s, bands);
	}
	e->saved += mean - taken;
	e->odd = !e->odd;
	e->second = e->granules == 2 && !e->second;
	if (e->second)
		return 0;
	/* the frame is complete. The next one can only reach back so far: what is saved beyond that is lost */
	e->saved -= -e->bits.have & 7;
	put(e, 0, -e->bits.have & 7);
	for (; e->saved > e->most * 8; e->saved -= 8)
		put(e, 0, 8);
	put_header(e);
	e->begin = e->saved / 8;
	e->at += e->frame;
	return (int)(e->bits.to - e->out) / e->frame * e->frame;
}

int enc_rest(struct enc *e)
{
	e->saved = e->begin = 0;
	e->bits.to = e->bits.stop = e->out + e->at;
	return e->at;
}

void enc_taken(struct enc *e, int bytes)
{
	memmove(e->out, e->out + bytes, sizeof(e->out) - (size_t)bytes);
	memset(e->out + sizeof(e->out) - bytes, 0, (size_t)bytes);
	e->at -= bytes;
	e->bits.to -= bytes;
	e->bits.stop -= bytes;
}

int enc_info(const struct enc *e, uint8_t *to, uint32_t frames, uint32_t bytes)
{
	uint32_t v[4] = { __builtin_bswap32(0x496e666f) /* Info */, 3u << 24, __builtin_bswap32(frames), __builtin_bswap32(bytes) };
	uint32_t head = __builtin_bswap32((e->granules == 2 ? 0xfffb0000 : 0xfff30000) | (second_half(e) & ~0x30u));
	memset(to, 0, (size_t)e->frame);
	memcpy(to, &head, 4);
	memcpy(to + e->head, v, 16);
	return e->frame;
}
