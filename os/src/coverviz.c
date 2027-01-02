/* The second look of Now playing: what is heard, as light over time and pitch. It is in memory only while it is to be seen, where the wallpaper is
 * otherwise (coverart.h). All about it: docs/dev/visualizer.md.
 *
 * Each row is a semitone, from the lowest string of a bass to where hearing ends. Each piece of sound, 24 or 26 ms, is a new column at the right. */
#include <string.h>
#include "codec.h"
#include "coverart.h"
#include "gfx.h"
#include "ui.h"
#include "player.h"
#include "viz.h"
#include "radio.h"

#define NOTES  104        /* rows */
#define LOWEST 41.2034f   /* Hz: E1 */
#define NEXT   1.0594631f /* a semitone */
#define BOTTOM 121        /* the row of the lowest note on the display */
#define LINE   123        /* and that of the line which shows how much of the song has been played */
#define N      512        /* samples of which a spectrum is made */
#define TAPS   16
#define LEAST  576        /* samples of a piece that are enough. Only the last one of a song may have fewer (player.c) */
#define OLD    (N - LEAST / 4)
#define ROUND  (LCD_W - 1)
#define STEP   290        /* from one of the 16 levels of light to the next, in 1/256ths of a doubling: 3.4 dB */
#define SILENT 5890       /* a sound as faint as that at its loudest gets the full light. No more, or silence would shine */

static struct {
	uint32_t there;                 /* it has begun */
	int now, shown;                 /* the newest column, they go round; the first one of the picture that is being made */
	int top;                        /* the loudest of the last seconds, in 1/256ths of a doubling */
	const int16_t *before;
	/* the end of what was heard; at a quarter of the rate; at a sixteenth: deep notes need more time to be told apart */
	int16_t tail[TAPS - 4], slow[OLD], slowest[N];
	uint8_t past[NOTES / 2][LCD_W]; /* how loud, 0 to 15, two notes in a byte */
} v;

/* Two samples by two others, and both products added; to 16 bits, as loud as possible at the most; and the lowest nine bits from right to left */
#ifdef SIM
static int pairs(int sum, const int16_t *a, const int16_t *b) { return sum + a[0] * b[0] + a[1] * b[1]; }
static int16_t within(int x) { return (int16_t)(x >> 15 > 32767 ? 32767 : x >> 15 < -32768 ? -32768 : x >> 15); }
static unsigned mirrored(unsigned i)
{
	unsigned j = 0;
	for (int k = 0; k < 9; k++)
		j |= (i >> k & 1) << (8 - k);
	return j;
}
#else
static inline int pairs(int sum, const int16_t *a, const int16_t *b)
{
	__asm__("smlad %0, %1, %2, %0" : "+r"(sum) : "r"(*(const int *)(const void *)a), "r"(*(const int *)(const void *)b));
	return sum;
}
static inline int16_t within(int x) { __asm__("ssat %0, #16, %0, asr #15" : "+r"(x)); return (int16_t)x; }
static inline unsigned mirrored(unsigned i) { __asm__("rbit %0, %0" : "+r"(i)); return i >> 23; }
#endif

/* n samples behind TAPS - 4 older ones, which are at `from`, become a quarter as many. What is too fast for the new rate is taken away. */
static void slower(const int16_t *from, int n, int16_t *to)
{
	static const int16_t tap[TAPS] __attribute__((aligned(4))) = {
		-274, -556, -639, -93, 1340, 3486, 5693, 7099, 7099, 5693, 3486, 1340, -93, -639, -556, -274
	};
	for (; (n -= 4) >= 0; from += 4) {
		int sum = 0;
		for (int i = 0; i < TAPS; i += 2)
			sum = pairs(sum, from + i, tap + i);
		*to++ = within(sum);
	}
}

/* A 16th, 64th, 256th, 512th and 576th of a whole turn */
static const float turn[][2] = {
	{ 0.92387953f, 0.38268343f }, { 0.99518473f, 0.09801714f }, { 0.99969882f, 0.02454123f }, { 0.99992470f, 0.01227154f }, { 0.99994050f, 0.01090831f }
};

/* Two sounds at once, as the real and the imaginary part of z: a and b, N samples of each; wide: LEAST of each, in stereo. What is behind the Nth is
 * added to the first ones, which changes nothing in the frequencies looked at here. */
static inline void put_in(float (*z)[2], const int16_t *a, const int16_t *b, int wide)
{
	const float *by = turn[3 + wide];
	float c = 1, s = 0;
	memset(z, 0, N * sizeof(*z));
	for (unsigned i = 0; i < N + (unsigned)wide * (LEAST - N); i++, a += 1 + wide, b += 1 + wide) {
		unsigned j = mirrored(i);
		z[j][0] += (float)(a[0] + a[wide]) * (1.08f - c); /* faded in and out, so that a tone stays in its row. Not to nothing: a click may be there */
		z[j][1] += (float)(b[0] + b[wide]) * (1.08f - c);
		float t = c * by[0] - s * by[1];
		s = s * by[0] + c * by[1];
		c = t;
	}
}

/* Spectra of h samples become some of 4 h */
static inline void four(float (*z)[2], int h)
{
	const float *by = turn[h > 1 ? h > 4 ? h > 16 ? 2 : 1 : 0 : 0];
	float re = 1, im = 0;
	for (int j = 0; j < h; j++) {
		float r2 = re * re - im * im, i2 = 2 * re * im;
		for (float *p = z[j]; p < z[N]; p += 8 * h) {
			float *q = p + 2 * h, *r = q + 2 * h, *t = r + 2 * h;
			float bx = q[0] * r2 - q[1] * i2, by_ = q[0] * i2 + q[1] * r2, dx = t[0] * r2 - t[1] * i2, dy = t[0] * i2 + t[1] * r2;
			float ax = p[0] + bx, ay = p[1] + by_, cx = r[0] + dx, cy = r[1] + dy;
			bx = p[0] - bx, by_ = p[1] - by_, dx = r[0] - dx, dy = r[1] - dy;
			float ex = cx * re - cy * im, ey = cx * im + cy * re, fx = dx * im + dy * re, fy = dy * im - dx * re;
			p[0] = ax + ex, p[1] = ay + ey, r[0] = ax - ex, r[1] = ay - ey;
			q[0] = bx + fx, q[1] = by_ + fy, t[0] = bx - fx, t[1] = by_ - fy;
		}
		float t = re * by[0] + im * by[1];
		im = im * by[0] - re * by[1];
		re = t;
	}
}

/* Two of N / 2 become one */
static inline void two(float (*z)[2])
{
	const float *by = turn[3];
	float re = 1, im = 0;
	for (float *p = z[0], *q = z[N / 2]; p < z[N / 2]; p += 2, q += 2) {
		float x = q[0] * re - q[1] * im, y = q[0] * im + q[1] * re, t = re * by[0] + im * by[1];
		q[0] = p[0] - x, q[1] = p[1] - y;
		p[0] += x, p[1] += y;
		im = im * by[0] - re * by[1];
		re = t;
	}
}

/* The spectrum falls into those of the two sounds: z[i] says then how much power each has below the frequency i */
static inline void add_up(float (*z)[2])
{
	float c = 0, s = 0;
	z[0][0] = z[0][1] = z[1][0] = z[1][1] = 0;
	for (float *p = z[1], *q = z[N - 1]; p < q; p += 2, q -= 2) {
		float x = p[0] + q[0], y = p[1] - q[1], u = p[1] + q[1], w = q[0] - p[0];
		p[0] = c;
		p[1] = s;
		c += x * x + y * y;
		s += u * u + w * w;
	}
}

/* How loud the two sounds of put_in() are at each pitch: as add_up() says it, of N for the whole rate */
static void spectra(float (*z)[2], const int16_t *a, const int16_t *b, int wide)
{
	put_in(z, a, b, wide);
	for (int h = 1; h < N / 4; h *= 4)
		four(z, h);
	two(z);
	add_up(z);
}

static float below(const float *z, float x)
{
	int i = (int)x;
	z += 2 * i;
	return z[0] + (z[2] - z[0]) * (x - (float)i);
}

/* The rows from `row` on, as long as they lie below `end` in this spectrum: *f is where the row is in one of the full rate, and this one is so many
 * times as slow. late: its sound is so many columns old, and there it takes away what the faster one had seen beside the tone. */
static int notes(const float *z, int row, float *f, float times, int late, uint8_t *lv)
{
	for (; row < NOTES && *f * times < (times > 1 ? 100.f : 250.f); row++, *f *= NEXT) {
		float x = *f * times + .5f, w = (x - .5f) * .0293f;
		w = w < .5f ? .5f : w;
		union { float f; int i; } e = { (below(z, x + w) - below(z, x - w)) * (1.f / 524288) + 1 };
		int l = (e.i >> 15) - (127 << 8) + (times > 1 ? 343 : 0) + row * 8; /* log2; high notes lifted a little */
		if (l > v.top)
			v.top = l;
		l = (l - v.top) / STEP + 16;
		l = l < 0 ? 0 : l > 15 ? 15 : l;
		uint8_t *p = &v.past[row / 2][(v.now - late) & ROUND];
		int up = row & 1 ? 4 : 0, was = *p >> up & 15;
		if (late && was < l)
			l = was;
		*p = (uint8_t)(l << up | (*p & 0xf0 >> up));
		unsigned band = (unsigned)(row - 3) / 4;
		if (!late && band < NBANDS && lv[band] < l * 17)
			lv[band] = (uint8_t)(l * 17);
	}
	return row;
}

static int hear(uint8_t *lv, const int16_t *s, int n)
{
	uint32_t hz = radio_state == RADIO_OFF ? song.hz : 48000;
	float z[N][2], f = LOWEST * N / (float)hz, g = f;
	int16_t *mono = (int16_t *)(void *)z, slow[OLD + PIECE / 4];
	memset(lv, 0, NBANDS);
	if (s == v.before || n < LEAST) /* the same piece once more, as at the beginning of a song */
		return 1;
	n &= ~15;
	v.before = s;
	v.now = (v.now + 1) & ROUND;
	v.top = v.top < SILENT ? SILENT : v.top - 6;
	memcpy(mono, v.tail, sizeof(v.tail));
	for (int i = 0; i < n; i++)
		mono[TAPS - 4 + i] = (int16_t)((s[2 * i] + s[2 * i + 1]) >> 1);
	memcpy(v.tail, mono + n, sizeof(v.tail));
	memcpy(slow, v.slow, sizeof(v.slow));
	slower(mono, n, slow + OLD);
	memcpy(v.slow, slow + n / 4, sizeof(v.slow));
	memmove(v.slowest, v.slowest + n / 16, sizeof(v.slowest) - (size_t)n / 8);
	slower(slow + OLD - (TAPS - 4), n / 4, v.slowest + N - n / 16);
	spectra(z, slow + OLD + n / 4 - N, v.slowest, 0);
	int row = notes(z[0], 0, &f, 4, 0, lv);
	notes(z[0] + 1, 0, &g, 16, (3580 + n / 2) / n, lv);
	spectra(z, s, s + 2 * (n - LEAST), 1); /* the first half of the piece, and the second */
	for (int i = 0; i < N / 2; i++)
		z[i][0] += z[i][1];
	row = notes(z[0], row, &f, 1, 0, lv);
	for (; row < NOTES; row++)
		v.past[row / 2][v.now] = 0;
	return 1;
}

static void row(int y, uint16_t *p)
{
	uint16_t light[32]; /* from the night over the accent to white */
	int r = BOTTOM - y;
	if (y == VIZ_TOP) /* a picture begins. While it is made, new columns may come */
		v.shown = v.now + 1;
	if (y == LINE)
		for (int x = 0; x < LCD_W; x++) {
			int far = x - (int)(viz_prog * (LCD_W - 1));
			p[x] = g_mix(p[x], far > -2 && far < 2 ? T->text : far < 0 ? T->accent : T->dim, far > 1 ? 4 : 12);
		}
	if ((unsigned)r >= NOTES)
		return;
	for (int i = 0; i < 32; i++)
		light[i] = i <= 16 ? g_mix(*p, T->accent, i) : i <= 24 ? g_mix(T->accent, T->glow, (i - 16) * 2) : g_mix(T->glow, T->text, (i - 24) * 2);
	if (r % 12 == 8) /* a faint point at each C, twice a second: so silence flows, too */
		for (int x = -v.shown & 15; x < LCD_W; x += 16)
			p[x] = light[x / 32 + 1];
	const uint8_t *past = v.past[r / 2];
	int up = r & 1 ? 4 : 0;
	for (int x = 0; x < LCD_W; x++) {
		int l = past[(v.shown + x) & ROUND] >> up & 15;
		if (!l)
			continue;
		l = l * (l + 3) >> 3;
		if (x < 32) /* it comes from the right, glowing, and is gone at the left */
			l = l * x >> 5;
		else if (x > LCD_W - 9)
			l += x - (LCD_W - 9);
		if (l)
			p[x] = light[l > 31 ? 31 : l];
	}
}

/* When it has just been loaded, the last of its variables still have what was in memory before: they lie over what the parts for covers share */
static int work(int top)
{
	(void)top;
	if (v.there != COVER_MAGIC)
		memset(&v, 0, sizeof(v));
	v.there = COVER_MAGIC;
	return IDLE;
}

VIZ_HEAD(cover_viz) = { COVER_MAGIC, work, hear, row };
