/* The tone of the music: five filters one after the other, a shelf at each end and three bells between them, and behind them a
 * limiter, so that what they raise still fits into 16 bits. */
#include <string.h>
#include "eq.h"
#include "codec.h"
#include "hw.h"
#include "settings.h"

/* What is not done for each sample: rather small than quick. And what there only is to do when something changes goes where there is
 * more room for it, the second part of the system (link.ld). */
#define SMALL __attribute__((noinline, optimize("Os")))
#define SELDOM __attribute__((noinline, optimize("Os"), section(".more.tone")))
#define LIST __attribute__((section(".more.tone_list")))

/* The bands of each, four bits with a sign, the lowest first. docs/MANUAL.md says what they are meant to do. */
#define T(a, b, c, d, e) ((a) & 15) | ((b) & 15) << 4 | ((c) & 15) << 8 | ((d) & 15) << 12 | ((e) & 15) << 16
const char tone_name[NTONES][10] LIST = { "Off", "Bass", "Rock", "Voice", "Clear", "Soft", "Pop", "Jazz", "Classical", "Hip hop", "Dance", "My own" };
static const uint32_t preset[NTONES] LIST = {
	T(0, 0, 0, 0, 0),
	T(5, 1, -1, 0, 1),
	T(3, 1, -2, 2, 3),
	T(-5, -1, 2, 3, -1),
	T(0, -2, 0, 3, 4),
	T(1, 1, 0, -3, -5),
	T(2, -1, 1, 2, 2),
	T(2, 1, -1, 1, 2),
	T(2, 0, 0, -1, 2),
	T(5, 2, -1, 1, 2),
	T(4, 0, -2, 1, 4),
};
static const uint8_t order[NTONES] LIST = { 0, 1, 2, 6, 7, 8, 9, 10, 3, 4, 5, TONE_OWN };

/* In each filter y = x + something, and only that is worked out: exact where there is little to do, and quicker. The bells do it
 * with a1, a2 and c, the shelves with the others; they leave a constant factor out, c + 1, which is part of the gain. */
struct filters {
	struct part { float c, d1, d2, a1, a2; } part[TONE_BANDS];
	float gain;
};
#define BLOCK 32 /* samples of a channel for each step of the limiter */
#define FADE 4   /* of these from silence to the full sound */
#define SILENT ~0u

static struct {
	uint32_t hz, channels; /* 0 = something new begins */
	uint32_t now;          /* the bands the filters are set to. 0 = the sound stays as it is, SILENT = there was none */
	struct filters f;
	struct {
		float z[2][2 * TONE_BANDS]; /* what they remember, for each channel */
		float less, usual;          /* how much the limiter takes away, and did on the whole lately */
		int hold;                   /* blocks until it forgets that */
	} m;
	float past[2][7];      /* halve(): what went into its filters last, and what came out */
	int second;            /* the next sample completes a pair */
} e EXTRA;
int tone_off;

SELDOM static uint32_t bands_of(int t)
{
	uint32_t b = preset[t];
	if (t == TONE_OWN)
		for (int i = TONE_BANDS; i--;)
			b = b << 4 | set.bands[i];
	return b;
}

SELDOM static int step_of(uint32_t b, int i)
{
	int v = (int)(b << (28 - 4 * i)) >> 28;
	return v < -TONE_MOST ? -TONE_MOST : v;
}

int tone_band(int t, int i) { return step_of(bands_of(t), i); }

SELDOM int tone_next(int t, int step)
{
	int i = 0;
	while (order[i] != t && i < NTONES - 1)
		i++;
	return order[(i + step + NTONES) % NTONES];
}

/* e to the power of y, for small ones */
SELDOM static float grown(float y)
{
	y = 1 + y / 16 * (1 + y / 32);
	y *= y;
	y *= y;
	y *= y;
	return y * y;
}
#define LOG10 2.3025851f

SELDOM static int shape(struct tone_shape *to, uint32_t b, uint32_t hz)
{
	static const uint16_t corner[TONE_BANDS] LIST = { 125, 230, 910, 3600, 6700 }; /* a shelf has half of its height there */
	/* Each filter reaches into the bands beside its own. With this much of each band the curve goes through all of them, in percent. */
	static const int8_t share[TONE_BANDS][TONE_BANDS] LIST = {
		{ 106, -19, 3, 0, 0 }, { -8, 106, -27, 4, 0 }, { 1, -18, 109, -20, 1 }, { 0, 3, -26, 105, -6 }, { 0, 0, 2, -10, 101 },
	};
	int n = TONE_BANDS;
	while (corner[n - 1] * 5u > hz * 2) /* too near half the rate */
		n--;
	for (int i = 0; i < TONE_BANDS; i++) {
		float x = 3.1415927f * corner[i] / (float)hz, y = x * x;
		int sum = 0;
		for (int j = 0; j < n; j++)
			sum += share[i][j] * step_of(b, j);
		to->corner[i] = x * (105 - 10 * y) / (105 - y * (45 - y));
		to->root[i] = i < n ? grown((float)sum * (TONE_DB / 100 * LOG10 / 80)) : 1;
	}
	return n;
}
int tone_shape(struct tone_shape *to, int t, uint32_t hz) { return shape(to, bands_of(t), hz); }

static float root(float x)
{
#ifdef SIM
	return __builtin_sqrtf(x);
#else
	__asm__("vsqrt.f32 %0, %0" : "+t"(x));
	return x;
#endif
}

SELDOM static void terms(float *to, float a, float b, float c)
{
	to[0] = a + b + c;
	to[1] = 2 * (c - a) / to[0];
	to[2] = (a - b + c) / to[0];
}

const float tone_width[TONE_BANDS] LIST = { 1 / .73f, 1 / .63f, 1 / .48f, 1 / .56f, 1 / .73f };

/* What is raised makes the rest quieter, as much as it takes for music to stay as loud as it was. */
SELDOM static void design(struct filters *f, uint32_t b, uint32_t hz)
{
	static const float weight[TONE_BANDS] LIST = { .25f, .36f, .22f, .14f, .03f }; /* of each band in how loud records are */
	struct tone_shape t;
	float loud = 0, gain = 1;
	shape(&t, b, hz);
	for (int i = 0; i < TONE_BANDS; i++) {
		struct part *p = &f->part[i];
		float r = t.root[i], a = r * r, k = t.corner[i], w = tone_width[i] * k, up = r * w, down = up, u[3], v[3];
		if (i && i < TONE_BANDS - 1) {
			up = w * a;
			down = w / a;
		}
		terms(u, i < TONE_BANDS - 1 ? 1 : a, up, i ? k * k : k * k * a);
		terms(v, i ? 1 : a, down, i < TONE_BANDS - 1 ? k * k : k * k * a);
		p->c = u[0] / v[0] - 1;
		p->d1 = u[1] - (p->a1 = v[1]);
		p->d2 = u[2] - (p->a2 = v[2]);
		if (up == down) /* a shelf */
			gain *= a * u[0] / v[0];
		loud += weight[i] * grown((float)step_of(b, i) * (TONE_DB * LOG10 / 10));
	}
	f->gain = loud > 1 ? gain / root(loud) : gain;
}

/* For each sample. Multiplying and adding take 2 cycles, both in one instruction 3: so the compiler shall not join them. */
#define QUICK __attribute__((noinline, optimize("fp-contract=off")))
#define SHELF(x, f, p, q) do { float r = f##a1 * p, t = f##a2 * p, y = x + p; p = f##d1 * x + q - r; q = f##d2 * x - t; x = y; } while (0)
#define BELL(x, f, p, q)  do { float t = f##c * x, u = t - p; p = f##a1 * u + q; q = f##a2 * u + t; x += u; } while (0)

/* the first three filters, for n samples of one channel */
QUICK static void lower(const struct part *f, float *z, const int16_t *s, float *v, int n)
{
	const float ld1 = f[0].d1, ld2 = f[0].d2, la1 = f[0].a1, la2 = f[0].a2;
	const float ac = f[1].c, aa1 = f[1].a1, aa2 = f[1].a2, bc = f[2].c, ba1 = f[2].a1, ba2 = f[2].a2;
	float p0 = z[0], q0 = z[1], p1 = z[2], q1 = z[3], p2 = z[4], q2 = z[5];
	uint32_t channels = e.channels;
	do {
		float x = *s;
		SHELF(x, l, p0, q0);
		BELL(x, a, p1, q1);
		BELL(x, b, p2, q2);
		*v = x;
		s += channels;
		v += channels;
	} while (--n);
	z[0] = p0; z[1] = q0; z[2] = p1; z[3] = q1; z[4] = p2; z[5] = q2;
}

typedef uint32_t __attribute__((may_alias)) bits;

/* the other two. peak: twice the bits of the highest sample in each block, as a number, if it is higher than what is there */
QUICK static void upper(const struct part *f, float *z, float *v, int n, uint32_t *peak)
{
	const float ac = f[3].c, aa1 = f[3].a1, aa2 = f[3].a2, hd1 = f[4].d1, hd2 = f[4].d2, ha1 = f[4].a1, ha2 = f[4].a2;
	float p0 = z[6], q0 = z[7], p1 = z[8], q1 = z[9];
	uint32_t channels = e.channels;
	for (; n > 0; n -= BLOCK) {
		uint32_t top = *peak;
		int m = n < BLOCK ? n : BLOCK;
		do {
			float x = *v;
			BELL(x, a, p0, q0);
			SHELF(x, h, p1, q1);
			*v = x;
			uint32_t u = *(bits *)v << 1;
			if (u > top)
				top = u;
			v += channels;
		} while (--m);
		*peak++ = top;
	}
	z[6] = p0; z[7] = q0; z[8] = p1; z[9] = q1;
}

SMALL static void filter(const struct filters *f, float z[2][2 * TONE_BANDS], const int16_t *s, float *v, int n, uint32_t *peak)
{
	for (uint32_t c = 0; c < e.channels; c++) {
		lower(f->part, z[c], s + c, v + c, n);
		upper(f->part, z[c], v + c, n, peak);
	}
}

/* rounded, from 0 to 65535 */
static inline uint32_t fit(float v)
{
	union { float f; uint32_t u; } x = { v + 32768.5f };
#ifdef SIM
	int i = (int)x.f;
	return (uint32_t)(i < 0 ? 0 : i > 65535 ? 65535 : i);
#else
	__asm__("vcvt.u16.f32 %0, %0, #0" : "+t"(x.f));
	return x.u;
#endif
}

/* two samples at a time, with a gain that goes on by d */
QUICK static void put(uint32_t *to, const float *v, int pairs, float gain, float d)
{
	do {
		uint32_t a = fit(*v++ * gain), b = fit(*v++ * gain);
		gain += d;
		*to++ = (a | b << 16) ^ 0x80008000;
	} while (--pairs);
}

/* Another tone while something plays: from the old to the new in a smooth curve. The old filters go on meanwhile. */
SELDOM static void change(const int16_t *s, float *v, int n, uint32_t want, uint32_t *peak)
{
	struct filters old = { .gain = 1 };
	float z[2][2 * TONE_BANDS], w[2 * BLOCK];
	int channels = (int)e.channels, end = n * channels;
	float step = 1 / (float)end;
	memcpy(z, e.m.z, sizeof(z));
	if (e.now)
		old = e.f;
	if (!want) { /* the limiter ends with the old sound */
		old.gain *= 1 - e.m.less;
		memset(&e.m, 0, sizeof(e.m));
	}
	design(&e.f, want, e.hz);
	e.m.usual = 0; /* that was for the old sound */
	old.gain /= e.f.gain;
	for (int i = 0; i < end; n -= BLOCK) {
		int m = n < BLOCK ? n : BLOCK;
		uint32_t top = 0;
		filter(&old, z, s + i, w, m, &top);
		filter(&e.f, e.m.z, s + i, v + i, m, &top);
		top = 0;
		for (float *was = w; was < w + m * channels; i++) {
			float x = (float)(i & -channels) * step;
			x *= x * (3 - 2 * x);
			v[i] = v[i] * x + *was++ * old.gain * (1 - x);
			uint32_t u = *(bits *)&v[i] << 1;
			if (u > top)
				top = u;
		}
		*peak++ = top;
	}
}

/* The first sound after silence does not begin at once, but within 3 ms: what is taken away at the end of block i then */
SELDOM static float rise(float less, int i)
{
	float x = (float)(i + 1) / FADE;
	return i < FADE ? 1 - (1 - less) * x * x * (3 - 2 * x) : less;
}

/* The limiter: how much of the sound it takes away in each block. More in time for a peak, not less before half of a deep wave is over,
 * then soon as much as was needed on the whole lately. That it forgets only after three seconds without another such peak, and
 * slowly: so loud music keeps one level and does not swell between its beats. */
SMALL static void limit(float *less, const uint32_t *peak, int blocks)
{
	float t = BLOCK / (float)e.hz, l = e.m.less;
	int second = (int)e.hz / BLOCK;
	for (int i = 0; i < blocks; i++) {
		union { uint32_t u; float f; } p = { peak[i] >> 1 };
		float need = 1 - 32768 / (p.f * e.f.gain + 1);
		if (need > l - .004f)
			e.m.hold = 3 * second;
		if (need > l)
			l = need;
		if (e.m.hold > 3 * second - second / 40)
			e.m.usual += (l - e.m.usual) * t * 12;
		else
			l += (e.m.usual - l) * t * 10;
		if (e.m.hold)
			e.m.hold--;
		else
			e.m.usual -= e.m.usual * t * .25f;
		less[i] = l;
	}
	less[blocks] = l;
	for (int i = blocks; --i;)
		if (less[i - 1] < less[i] - .07f)
			less[i - 1] = less[i] - .07f;
}

SMALL static void work(int16_t *s, int n, uint32_t want)
{
	float v[2 * PIECE + 1], less[PIECE / BLOCK + 1], was;
	uint32_t peak[PIECE / BLOCK];
	int channels = (int)e.channels, fresh = e.now == SILENT;
	if (fresh) {
		memset(&e.m, 0, sizeof(e.m));
		design(&e.f, want, e.hz);
	}
	if (want != e.now && !fresh) {
		change(s, v, n, want, peak);
	} else {
		memset(peak, 0, sizeof(peak));
		filter(&e.f, e.m.z, s, v, n, peak);
	}
	v[n * channels] = 0;
	was = fresh ? 1 : e.m.less;
	limit(less, peak, (n + BLOCK - 1) / BLOCK);
	for (int i = 0, at = 0; n > 0; i++, n -= BLOCK, at += BLOCK * channels) {
		int pairs = ((n < BLOCK ? n : BLOCK) * channels + 1) / 2;
		float next = less[i] > less[i + 1] ? less[i] : less[i + 1];
		if (fresh)
			next = rise(next, i);
		put((uint32_t *)(void *)(s + at), v + at, pairs, (1 - was) * e.f.gain, (was - next) * e.f.gain / (float)pairs);
		was = next;
	}
	e.m.less = was;
}

void tone(int16_t *s, int n, uint32_t channels, uint32_t hz)
{
	uint32_t want = tone_off ? 0 : bands_of(set.tone);
	if (e.hz != hz || e.channels != channels) {
		e.hz = hz;
		e.channels = channels;
		e.now = SILENT;
	}
	if (want || (e.now && e.now != SILENT)) /* otherwise the sound stays as it is, to the last bit */
		work(s, n, want);
	e.now = want;
}

void tone_reset(void) { memset(&e, 0, sizeof(e)); }
uint32_t tone_rate(void) { return e.hz; }

/* n all-pass filters, one after the other: z holds what was last before, between and behind them. */
static float pass(float x, float *z, const float *k, int n)
{
	for (; n--; z++) {
		float y = (x - z[1]) * *k++ + z[0];
		z[0] = x;
		x = y;
	}
	return z[0] = x;
}

/* Of each pair of samples the first goes through one chain of all-pass filters, the second through another. In their sum
 * everything up to 21 kHz of 96 is as it was, and what would come out as something else, from 28 kHz on, is 80 dB lower. */
int halve(int16_t *to, const int16_t *s, int n, uint32_t channels)
{
	static const float first[2] = { .22111324f, .6510295f }, second[3] = { .06110633f, .43053378f, .8766859f };
	int m = 0;
	for (; n--; s += channels, e.second = !e.second) {
		for (uint32_t c = 0; c < channels; c++) {
			float *z = e.past[c];
			if (e.second)
				*to++ = rounded((pass(s[c], z, second, 3) + z[6]) / 2);
			else
				pass(s[c], z + 4, first, 2);
		}
		m += e.second;
	}
	return m;
}
