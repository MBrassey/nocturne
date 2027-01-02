/* The noise filter of the Recorder. It takes pieces of 512 samples apart into 257 frequencies 94 times a second, turns down those in which there is
 * only noise, and puts them together again. Each piece begins in the middle of the one before, and rises and falls as half a sine: so the two add
 * up to what was there if nothing is turned down.
 *
 * What is noise? Whatever is there all the time. For each frequency it is estimated how probable a voice is, from how far it stands out from the
 * noise so far; as much as it is not, the noise follows what is heard (T. Gerkmann, R. C. Hendriks: Unbiased MMSE-based noise power estimation
 * with low complexity and low tracking delay, 2012). How far a frequency is turned down follows from its distance to the noise now and a moment
 * ago (Y. Ephraim, D. Malah: Speech enhancement using a minimum mean-square error log-spectral amplitude estimator, 1985): with the past in it
 * the noise that is left does not chirp. It never goes down all the way, or voices would stand in holes. */
#include "quiet.h"
#include <string.h>

#define N QUIET_LINES /* numbers with a real and an imaginary part: two samples each */

/* A Fourier transform of 256 complex numbers, four at a time. With both parts exchanged it is the way back */
static void transform(const struct quiet *q, float *x)
{
	for (int i = 0; i < N; i++) {
		int j = (i & 3) << 6 | (i & 12) << 2 | (i >> 2 & 12) | i >> 6;
		if (j > i)
			for (int k = 0; k < 2; k++) {
				float t = x[2 * i + k];
				x[2 * i + k] = x[2 * j + k];
				x[2 * j + k] = t;
			}
	}
	for (int size = 1; size < N; size *= 4)
		for (int k = 0; k < size; k++) {
			float w[6];
			for (int m = 0, step = k * (N / 2 / size), turn = step; m < 6; m += 2, turn += step) { /* sine[i] is sin(2 pi i / 512) */
				w[m] = turn < N ? q->sine[turn + N / 2] : -q->sine[turn - N / 2];
				w[m + 1] = -q->sine[turn];
			}
			for (float *a = x + 2 * k; a < x + 2 * N; a += 8 * size) {
				float *b = a + 2 * size, *c = b + 2 * size, *d = c + 2 * size;
				float br = b[0] * w[0] - b[1] * w[1], bi = b[0] * w[1] + b[1] * w[0];
				float cr = c[0] * w[2] - c[1] * w[3], ci = c[0] * w[3] + c[1] * w[2];
				float dr = d[0] * w[4] - d[1] * w[5], di = d[0] * w[5] + d[1] * w[4];
				float er = a[0] + cr, ei = a[1] + ci, fr = a[0] - cr, fi = a[1] - ci;
				float gr = br + dr, gi = bi + di, hr = br - dr, hi = bi - di;
				a[0] = er + gr;
				a[1] = ei + gi;
				b[0] = fr + hi;
				b[1] = fi - hr;
				c[0] = er - gr;
				c[1] = ei - gi;
				d[0] = fr - hi;
				d[1] = fi + hr;
			}
		}
}

static float root(float x)
{
#ifdef __arm__
	__asm__("vsqrt.f32 %0, %0" : "+t"(x));
	return x;
#else
	return __builtin_sqrtf(x);
#endif
}

/* 2 to the power of x, to about a 300th of it */
static float power(float x)
{
	union { uint32_t i; float f; } u;
	if (x < -40)
		return 0;
	int n = (int)(x + 1000) - 1000;
	x -= (float)n;
	u.i = (uint32_t)(n + 127) << 23;
	return u.f * (1.0f + x * (0.6565f + x * 0.3435f));
}

#define FLOOR 0.2f       /* -14 dB: so much of the noise always stays */
#define PAST 0.97f       /* how much the moment before counts */
#define STANDS_OUT 31.6f /* 15 dB: as far as a voice stands out from the noise where it is */

/* What is to be left of band k, which has this power now */
static float left(struct quiet *q, int k, float now)
{
	float calm = q->calm[k], over = now * calm; /* so far above the noise */
	/* is that a voice? */
	float p = over > 12.0f ? 1.0f : 1.0f / (1.0f + (1.0f + STANDS_OUT) * power(-1.4427f * STANDS_OUT / (1.0f + STANDS_OUT) * over));
	int sure = q->sure[k] + (((int)(p * 255.0f) - q->sure[k]) * 13 + 64) / 128; /* a tenth */
	q->sure[k] = (uint8_t)sure;
	if (sure >= 250 && p > 0.99f) /* for so long, that it may be noise after all */
		p = 0.99f;
	/* a fifth of the way, as far as it is not: noise = 0.8 noise + 0.2 (p noise + (1 - p) now) */
	calm /= 1.0f + 0.2f * (1.0f - p) * (over - 1.0f) + 0.01f * calm;
	q->calm[k] = calm;
	over = now * calm + 1e-6f;
	/* how far does it stand out, now and a moment ago? */
	float far = PAST * q->voice[k] * calm + (over > 1.0f ? (1.0f - PAST) * (over - 1.0f) : 0);
	float g = far / (1.0f + far), v = g * over;
	/* The square of what is left: that of g, times e to the exponential integral of v, but for 0.03 dB */
	g = g * g + (v < 5.0f ? 0.5615f * g / (over * (1.0f + v * (0.7f + v * 0.65f))) : 0);
	if (g > 1.0f)
		g = 1.0f;
	if (g < FLOOR * FLOOR)
		g = FLOOR * FLOOR;
	q->voice[k] = g * now;
	return root(g);
}

void quiet_open(struct quiet *q)
{
	memset(q, 0, sizeof(*q));
	/* a turn by pi/256 again and again, and back to the length 1 */
	float s = 0, c = 1;
	for (int i = 0; i < 3 * N / 2; i++) {
		q->sine[i] = s;
		float t = s * 0.99992470184f + c * 0.01227153829f;
		c = c * 0.99992470184f - s * 0.01227153829f;
		s = t;
	}
}

static int16_t whole(float x)
{
	x += x < 0 ? -0.5f : 0.5f;
	return (int16_t)(x > 32767 ? 32767 : x < -32768 ? -32768 : x);
}

void quiet(struct quiet *q, int16_t *in)
{
	float *x = q->work;
	const float *rise = q->sine, *fall = rise + N / 2;
	for (int i = 0; i < N; i++) { /* the window: half a sine */
		float w = 0.5f * (rise[i / 2] + rise[(i + 1) / 2]), u = 0.5f * (fall[i / 2] + fall[(i + 1) / 2]);
		x[i] = (float)q->before[i] * w;
		x[N + i] = (float)in[i] * u;
	}
	memcpy(q->before, in, sizeof(q->before));
	transform(q, x);
	/* Two real samples were taken for a complex number: frequency k is in k and N - k. */
	for (int k = 1; k <= N / 2; k++) {
		int m = N - k;
		float c = fall[k], s = rise[k];
		float ar = 0.5f * (x[2 * k] + x[2 * m]), ai = 0.5f * (x[2 * k + 1] - x[2 * m + 1]);
		float br = 0.5f * (x[2 * k + 1] + x[2 * m + 1]), bi = -0.5f * (x[2 * k] - x[2 * m]);
		float tr = br * c + bi * s, ti = bi * c - br * s;
		float r1 = ar + tr, i1 = ai + ti, r2 = ar - tr, i2 = ti - ai; /* k, and m */
		float p1 = r1 * r1 + i1 * i1, p2 = r2 * r2 + i2 * i2;
		if (q->turns < 8) { /* the first tenth of a second is taken for noise */
			float n = (float)q->turns; /* the mean */
			q->calm[k] = (n + 1) / ((q->calm[k] ? n / q->calm[k] : 0) + p1 + 0.01f);
			q->calm[m] = (n + 1) / ((q->calm[m] ? n / q->calm[m] : 0) + p2 + 0.01f);
		}
		float g1 = left(q, k, p1), g2 = k == m ? g1 : left(q, m, p2);
		if (k <= 2) /* nobody speaks so low */
			g1 *= k == 1 ? 0.0f : 0.5f;
		r1 *= g1, i1 *= g1, r2 *= g2, i2 *= g2;
		ar = 0.5f * (r1 + r2), ai = 0.5f * (i1 - i2);
		tr = 0.5f * (r1 - r2), ti = 0.5f * (i1 + i2);
		br = tr * c - ti * s, bi = ti * c + tr * s;
		x[2 * k] = ar - bi;
		x[2 * k + 1] = ai + br;
		x[2 * m] = ar + bi;
		x[2 * m + 1] = br - ai;
	}
	x[0] = x[1] = 0;
	q->turns += q->turns < 8;
	/* and back: with the parts exchanged */
	for (int i = 0; i < 2 * N; i += 2) {
		float t = x[i];
		x[i] = x[i + 1];
		x[i + 1] = t;
	}
	transform(q, x);
	for (int i = 0; i < N; i++) {
		float w = 0.5f * (rise[i / 2] + rise[(i + 1) / 2]) / N, u = 0.5f * (fall[i / 2] + fall[(i + 1) / 2]) / N;
		in[i] = whole(x[i ^ 1] * w + (float)q->tail[i]);
		q->tail[i] = whole(x[N + (i ^ 1)] * u);
	}
}
