/* Ogg Vorbis, one or two channels. The file is made of pages. Each begins with the lengths of the packets in it, and a packet may go
 * on in the next one. Pages of other streams, such as pictures, may lie in between, and whole songs may follow one another, as in
 * recordings of internet radio. One packet is a block of sound: a coarse curve over the frequencies (the floor), and what is left
 * when the spectrum is divided by it (the residue), in codes from books that every encoder makes itself and puts at the beginning
 * of the file. */
#include <string.h>
#include "codec.h"
#include "bits.h"
#include "player.h"
#include "audio.h"

#define FAST __attribute__((optimize("O2")))
#define LONGEST 4096        /* samples a window covers. 8192 would be allowed, but no encoder is known to use it, and there is no room */
#define HEAD 282            /* bytes of a page before what is in it, at most */
#define MOST (INBUF - 2048 - HEAD) /* bytes of a packet. The player reads on only while 2048 are free, and the next head must come in, too */
#define POINTS 65           /* of a floor */
#define PARTS 512           /* of a residue in one block */
#define LINKS 32            /* songs in one file whose places are remembered */
#define SPARE 4480          /* bytes more for the books: what is left of the place for the decoder itself (link.ld) */

enum { GOES_ON = 1, BEGIN = 2, END = 4 }; /* what the flags of a page say */

struct page {
	uint32_t at, size, serial, number;
	int64_t ends; /* samples of the stream up to the last packet that ends on it, -1 = none does */
	uint8_t flags, segs;
};

/* A code book. The codes are in their own order, each as entry << 5 | (length - 1). They leave no gap: so their lengths tell where
 * each begins, and the codes themselves need not be kept. */
struct book {
	const uint16_t *first; /* for every value of the next `bits` bits: the first code that begins like that, or is all of it */
	const uint8_t *code;   /* 2 bytes each, or 3 if `wide` */
	const float *value;    /* 0 = an entry is only a number. Else it stands for `dims` numbers: all combinations of */
	uint16_t each;         /* so many values; or if 0 they are listed, behind the lowest and the step between two of them, */
	uint16_t dims, count;
	uint8_t bits, wide, bytes, sum; /* in so many bytes each. sum: each is added to the one before */
};

struct group { uint8_t dims, sub, master, book[8]; }; /* points of a floor that are packed alike. book: + 1, 0 = none */
struct floor {
	uint8_t kind, parts, points, scale;
	const uint8_t *part;       /* the group of each part. Kind 0: its books */
	const struct group *group;
	const uint16_t *x;         /* where the points are; from the lowest to the highest; and between which two others each is foretold */
	const uint8_t *order, *low, *high;
	const uint8_t *rise[2];    /* kind 0: from one line to the next, on the scale of hearing, for the sizes of blocks it is used with */
	uint16_t map, rate;
	uint8_t offset;
};
struct residue {
	uint32_t begin, end, part;
	const uint8_t *book; /* for each class and each of 8 stages: + 1, 0 = none */
	uint8_t kind, classes, classbook, stages;
};
struct map { uint8_t floor[2], residue[2], apart, first, couple; }; /* couple: 1 + the channel that is the magnitude, 0 = none */

static struct {
	/* what the headers say */
	struct book *book;
	struct floor *floor;
	struct residue *residue;
	struct map *map;
	uint32_t books, floors, residues, maps, modes, mode_bits;
	uint8_t mode[64];    /* the map, + 128 for long blocks */
	uint32_t size[2];    /* of the windows, short and long */
	uint32_t halved;     /* so many times the rate is halved, by leaving out the upper part of the spectrum. `size` and all times are in what is left */
	float *past[2];      /* what of each channel is still to be faded out: half of that, the rest mirrors it */
	int16_t *rest;       /* the samples of a block, until all have gone into pieces */
	int16_t *side;       /* 0, or with the longest windows: those of the first channel, while `rest` is the spectrum of the second */

	/* the page song_in is at, and the packet */
	struct page page;
	uint8_t lace[255];   /* lengths, 255 = the packet goes on */
	uint32_t seg;        /* the next of them */
	int last;            /* the last with which a packet ends, -1 = none does */
	uint32_t part;       /* bytes of the packet that are together, in front of song_in[song.at] */
	uint32_t whole;      /* all of it is: so many. 0 = not yet */
	uint32_t pass;       /* bytes to come of a page that belongs to another stream */
	int torn;            /* the packet's beginning is missing: the rest is left out */
	int over;            /* another stream begins at `next`, or that is where the song ends */
	uint32_t next;
	const uint8_t *in;
	uint32_t bit, end;   /* of the packet */

	/* where the song is. Times are in samples from its beginning, those on the pages from that of the stream */
	int64_t pos, want;   /* the end of the block before; nothing is heard before `want` */
	int known;           /* pos is right */
	uint32_t was;        /* the size of the block before, 0 = there was none */
	int primed;          /* `past` is what is left of it */
	uint32_t half_done;  /* the first channel is done, the second comes with the next call */
	uint32_t at_rest, rest_end; /* which samples of `rest` are still to be heard */
	int64_t rest_begins; /* when the first of all there would be */
	uint32_t made;       /* samples of a piece that is not full yet */

	/* the stream, and all those in the file that are known so far */
	uint32_t serial, begin, limit; /* begin: the first page with sound; limit: where it ends, 0 = not known yet */
	int alone;                     /* no others are mixed into it */
	int64_t first, zero;           /* the time on the pages of the first sample there is, and of the first to be heard */
	int64_t length;                /* of all there is to be heard */
	uint32_t link[LINKS];
	int64_t since[LINKS];
	int links, now, ready;         /* ready: what the headers of number `now` say is there */
	uint32_t sought;               /* the second that the song is to go on at, and 1, while it is still looked for. 0 = it is not */

	/* song_in while the headers are read: a part of the file */
	uint32_t from, got;
	uint32_t at, left;   /* the next byte of the packet, and how many follow it there */
	int done, lack;      /* it ends after them; it ended too early */
	uint32_t bits;
	int have;

	struct { uint8_t *at, *end; } room[4];
} v;
static uint8_t spare[SPARE] __attribute__((aligned(4)));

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

static inline uint32_t mirrored(uint32_t w) /* the first bit last */
{
#ifdef SIM
	w = (w >> 1 & 0x55555555) | (w & 0x55555555) << 1;
	w = (w >> 2 & 0x33333333) | (w & 0x33333333) << 2;
	w = (w >> 4 & 0x0f0f0f0f) | (w & 0x0f0f0f0f) << 4;
	return __builtin_bswap32(w);
#else
	__asm__("rbit %0, %0" : "+r"(w));
	return w;
#endif
}

static inline int16_t sample(float x) /* the nearest there is */
{
#ifdef SIM
	return (int16_t)(x > 32767 ? 32767 : x > -32768 ? __builtin_lrintf(x) : -32768);
#else
	int s;
	__asm__("vcvtr.s32.f32 %1, %1\n vmov %0, %1\n ssat %0, #16, %0" : "=r"(s), "+t"(x));
	return (int16_t)s;
#endif
}

static inline int width(uint32_t x) { return x ? 32 - __builtin_clz(x) : 0; } /* bits of a number */

/* sin(pi/2 * x), -1 to 1 */
static float sine(float x)
{
	float s = 1;
	x *= 1.57079633f;
	for (int k = 14; k > 2; k -= 2)
		s = 1 - x * x / (float)(k * (k + 1)) * s;
	return x - x * (x * x / 6 * s);
}

static float cosine(float angle)
{
	float x = (1.57079637f - angle - 4.37113883e-8f) * .636619772f;
	for (int i = 0; i < 99 && (x > 1 || x < -1); i++)
		x = (x > 0 ? 2 : -2) - x;
	return sine(x);
}

/* e^x */
static float power(float x)
{
	x *= 1.44269504f;
	if (!(x > -126))
		return 0;
	int n = x < 126 ? (int)(x + 126.5f) - 126 : 126;
	union { uint32_t u; float f; } two = { (uint32_t)(n + 127) << 23 };
	x = (x < 126 ? x - (float)n : 0) * .693147181f;
	return two.f * (1 + x * (1 + x / 2 * (1 + x / 3 * (1 + x / 4 * (1 + x / 5 * (1 + x / 6))))));
}

/* Times can have more than 32 bits. The compiler's functions to divide those, or to make a float of them, would lie in the memory that
 * is always taken, not only while a song of this kind plays: so they are done in parts. */

/* So many samples: the seconds, and how many are left over */
__attribute__((noinline)) static uint32_t seconds(uint64_t t, uint32_t *left)
{
	uint32_t s = 0, rest = 0;
	for (int i = 0; i < 4; i++, t <<= 16) { /* the rate has only 16 bits */
		rest = rest << 16 | (uint32_t)(t >> 48);
		s = s << 16 | rest / song.hz;
		rest %= song.hz;
	}
	*left = rest;
	return s;
}

static float real(uint64_t x) { return (float)(uint32_t)(x >> 32) * 4294967296.f + (float)(uint32_t)x; }

/* About n * a / b, at most n */
__attribute__((noinline)) static uint32_t share(uint32_t n, uint64_t a, uint64_t b)
{
	float x = real(a) / real(b);
	return x < 1 ? (uint32_t)((float)n * x) : n;
}

/* ---------- from the spectrum to the sound ---------- */

struct complex { float re, im; };

/* A quarter of a circle, in a quarter as many steps as the window has samples. Made for each block, which takes less than 0.1 ms: the
 * memory to keep it would be missing for the books. */
struct circle {
	uint32_t n;
	float half; /* 1/2 of the sine in the middle between two of these, divided by their average */
	float sine[LONGEST / 4 + 1];
};

/* By halves: each sine is the average of those around it, divided by the cosine of how far they are away */
FAST static void circle(struct circle *o, uint32_t n)
{
	float c = .707106781f, *s = o->sine;
	o->n = n;
	s[0] = 0;
	s[n] = 1;
	for (uint32_t step = n / 2; step; step /= 2) {
		float half = .5f / c;
		for (uint32_t i = step; i < n; i += 2 * step)
			s[i] = (s[i - step] + s[i + step]) * half;
		c = root(.5f + c / 2);
	}
	o->half = .5f / c;
}

/* Fourier transform of o->n complex numbers, a power of 2, in place, two steps at a time */
FAST static void fourier(struct complex *z, const struct circle *o)
{
	uint32_t n = o->n;
	int bits = 31 - __builtin_clz(n);
	struct complex *end = z + n, *p;
	for (uint32_t i = 1; i < n; i++) {
		uint32_t j = mirrored(i) >> (32 - bits);
		if (i < j) {
			struct complex t = z[i];
			z[i] = z[j];
			z[j] = t;
		}
	}
	uint32_t h = 1;
	if (bits & 1) {
		for (p = z; p < end; p += 2) {
			float re = p[1].re, im = p[1].im;
			p[1].re = p[0].re - re;
			p[1].im = p[0].im - im;
			p[0].re += re;
			p[0].im += im;
		}
		h = 2;
	}
	for (; h < n; h *= 4)
		for (uint32_t k = 0; k < h; k++) {
			float s1 = o->sine[k * (n / h)], c1 = o->sine[n - k * (n / h)];
			float c2 = c1 * c1 - s1 * s1, s2 = 2 * c1 * s1, c3 = c1 * c2 - s1 * s2, s3 = s1 * c2 + c1 * s2;
			for (p = z + k; p < end; p += 4 * h) {
				struct complex *q = p + h, *r = q + h, *s = r + h;
				float br = q->re * c2 + q->im * s2, bi = q->im * c2 - q->re * s2;
				float cr = r->re * c1 + r->im * s1, ci = r->im * c1 - r->re * s1;
				float dr = s->re * c3 + s->im * s3, di = s->im * c3 - s->re * s3;
				float ur = p->re - br, ui = p->im - bi, vr = cr - dr, vi = ci - di;
				br += p->re;
				bi += p->im;
				cr += dr;
				ci += di;
				p->re = br + cr;
				p->im = bi + ci;
				r->re = br - cr;
				r->im = bi - ci;
				q->re = ur + vi;
				q->im = ui - vr;
				s->re = ur - vi;
				s->im = ui + vr;
			}
		}
}

/* x[i] = sum of x[k] * cos(pi / n * (i + 1/2) * (k + 1/2)), in place, by a Fourier transform of half as many numbers. It holds the
 * second quarter of what the window will be laid over, and backwards the last; the others mirror them. */
FAST static void transform(float *x, const struct circle *o)
{
	uint32_t n = 2 * o->n;
	const float *up = o->sine, *down = up + o->n;
	float s0 = sine(.5f / (float)n), c0 = root(1 - s0 * s0), c = 1, s = 0;
	for (float *p = x, *q = x + n - 2; p < q; p += 2, q -= 2) {
		float a = p[0], b = q[1], d = q[0], e = p[1], cc = c * c0 - s * s0, ss = s * c0 + c * s0;
		p[0] = a * cc + b * ss;
		p[1] = b * cc - a * ss;
		c = *--down;
		s = *++up;
		cc = s * c0 - c * s0;
		ss = c * c0 + s * s0;
		q[0] = d * cc + e * ss;
		q[1] = e * cc - d * ss;
	}
	fourier((struct complex *)x, o);
	up = o->sine;
	down = up + o->n;
	c = 1;
	s = 0;
	for (float *p = x, *q = x + n - 2; p < q; p += 2, q -= 2) {
		float a = p[0], b = p[1], d = q[0], e = q[1];
		p[0] = a * c + b * s;
		q[1] = a * s - b * c;
		c = *--down;
		s = *++up;
		q[0] = d * s + e * c;
		p[1] = d * c - e * s;
	}
}

/* Fades from the block before, or what is left of it, over to this one: was + o->n samples, `step` apart */
FAST static void blend(float *const *x, float *const *past, uint32_t channels, uint32_t was, const struct circle *o, int16_t *to, uint32_t step)
{
	const float K = 32768;
	uint32_t now = o->n, q = was < now ? was : now, lead = was - q, r = now / q;
	const float *angle = o->sine + now - r / 2, half = r > 1 ? .5f : o->half;
	int16_t *then = to + was * step;
	for (uint32_t i = 0; i < lead; i++, to += step)
		for (uint32_t k = 0; k < channels; k++)
			to[k] = sample(past[k][i] * K);
	for (uint32_t i = 0; i < q; i++, angle -= r, to += step) {
		/* The window: sin(pi/2 * sin(a)^2), and what it is at the other end. c = cos(2a) */
		float c = (angle[0] + angle[-(int)(r & 1)]) * half, cc = c * c;
		float sn = c * (K * .785398161f + cc * (K * -.0807454348f + cc * (K * .00249000713f + cc * (K * -3.59545078e-5f))));
		float cs = K * .999999972f + cc * (K * -.308424254f + cc * (K * .0158499153f + cc * (K * -3.18880508e-4f)));
		float rise = (cs - sn) * .707106781f, fall = (cs + sn) * .707106781f;
		int16_t *b = then + (q - 1 - i) * step;
		for (uint32_t k = 0; k < channels; k++) {
			float a = past[k][lead + i], y = x[k][2 * now - q + i];
			to[k] = sample(a * fall + y * rise);
			b[k] = sample(a * rise - y * fall);
		}
	}
	for (uint32_t i = q; i < now; i++)
		for (uint32_t k = 0; k < channels; k++)
			then[i * step + k] = sample(x[k][2 * now - 1 - i] * -K);
}

/* ---------- unpacking a block ---------- */

static uint32_t get(int n) /* 0 to 25 bits, the first is the lowest */
{
	uint32_t w;
	__builtin_memcpy(&w, v.in + (v.bit >> 3), 4);
	w = w >> (v.bit & 7) & ((1u << n) - 1);
	v.bit += (uint32_t)n;
	return w;
}

static inline uint32_t code_at(const struct book *b, uint32_t i)
{
	if (!b->wide)
		return ((const uint16_t *)b->code)[i];
	uint32_t w;
	__builtin_memcpy(&w, b->code + 3 * i, 4);
	return w & 0xffffff;
}

/* The next code of a book: its entry. The caller sees by v.bit when the packet was over before that. */
__attribute__((always_inline)) static inline uint32_t code(const struct book *b)
{
	const uint8_t *p = v.in + (v.bit >> 3);
	uint32_t w, shift = v.bit & 7, size;
	__builtin_memcpy(&w, p, 4);
	w = mirrored(w >> shift | (uint32_t)p[4] << 1 << (31 - shift));
	uint32_t i = b->first[w >> (32 - b->bits)], c;
	for (w <<= b->bits;; i++, w -= size) {
		c = code_at(b, i);
		int more = (int)(c & 31) + 1 - b->bits; /* bits of the code behind those looked up */
		if (more <= 0 || w < (size = 1u << (32 - more)))
			break;
	}
	v.bit += (c & 31) + 1;
	return c >> 5;
}

/* number k of the vector that entry e stands for */
static float number(const struct book *b, uint32_t e, uint32_t k)
{
	const float *value = b->value;
	if (b->each) {
		while (k--)
			e /= b->each;
		return value[e % b->each];
	}
	k += e * b->dims;
	return value[0] + value[1] * (float)(b->bytes == 1 ? ((const uint8_t *)(value + 2))[k] : ((const uint16_t *)(value + 2))[k]);
}

/* Reads vectors and adds them to n lines, of which the second is `step` bytes from the first and the third `both`, and so on by turns.
 * 0 = the packet is over */
FAST static int vectors(const struct book *b, uintptr_t line, int n, intptr_t step, intptr_t both)
{
	uint32_t each = b->each, sums = b->sum;
	const float *value = b->value;
	for (; n > 0; n -= b->dims) {
		uint32_t e = code(b);
		float sum = 0;
		if (v.bit > v.end)
			return 0;
		for (uint32_t k = 0; k < b->dims; k++) {
			float x = sum;
			if (each) {
				uint32_t rest = e / each;
				x += value[e - rest * each];
				e = rest;
			} else {
				x += number(b, e, k);
			}
			if (sums)
				sum = x;
			*(float *)line += x;
			line += (uintptr_t)step;
			step = both - step;
		}
	}
	return 1;
}

/* What is left of the spectrum, of one channel or of two together; without those that are not `on` */
static void residue(const struct residue *r, float *const *x, const int *on, uint32_t channels, uint32_t lines)
{
	float unheard = 0;
	uint8_t class[2][PARTS];
	const struct book *classes = &v.book[r->classbook];
	uint32_t turns = r->kind == 2 && channels == 2; /* both as one, the lines by turns */
	if (turns)
		lines *= 2;
	uint32_t end = r->end < lines << v.halved ? r->end : lines << v.halved, parts = r->begin < end ? (end - r->begin) / r->part : 0;
	for (uint32_t stage = 0; stage < r->stages; stage++)
		for (uint32_t p = 0; p < parts; p++) {
			for (uint32_t c = 0; c < channels - turns && !stage && p % classes->dims == 0; c++) {
				if (!on[c])
					continue;
				uint32_t e = code(classes);
				if (v.bit > v.end)
					return;
				for (uint32_t k = classes->dims; k--; e /= r->classes)
					if (p + k < parts)
						class[c][p + k] = (uint8_t)(e % r->classes);
			}
			for (uint32_t c = 0; c < channels - turns; c++) {
				int number = on[c] ? r->book[class[c][p] * 8 + stage] : 0;
				if (!number)
					continue;
				const struct book *b = &v.book[number - 1];
				uint32_t at = r->begin + p * r->part, size = r->part;
				if (at + size > lines) { /* of the upper part, which is left out */
					if (!vectors(b, (uintptr_t)&unheard, (int)size, 0, 0))
						return;
				} else if (turns) {
					if (!vectors(b, (uintptr_t)(x[0] + at / 2), (int)size, (intptr_t)x[1] - (intptr_t)x[0], 4))
						return;
				} else if (r->kind) {
					if (!vectors(b, (uintptr_t)(x[c] + at), (int)size, 4, 8))
						return;
				} else {
					for (uint32_t i = 0; i < size / b->dims; i++)
						if (!vectors(b, (uintptr_t)(x[c] + at + i), 1, 4 * (intptr_t)(size / b->dims), 8 * (intptr_t)(size / b->dims)))
							return;
				}
			}
		}
}

/* The floor of a channel: points joined by lines, on a scale of decibels. Only those are packed that are not where the ones beside
 * them make one expect them: the others are kept as ~y. 0 = there is no sound, or it is damaged */
static int points_read(const struct floor *f, int *y)
{
	static const uint16_t height[4] = { 256, 128, 86, 64 };
	int range = height[f->scale - 1], bits = width((uint32_t)range - 1), n = 2;
	if (!get(1))
		return 0;
	y[0] = (int)get(bits);
	y[1] = (int)get(bits);
	if (y[0] >= range || y[1] >= range)
		return 0;
	for (int i = 0; i < f->parts; i++) {
		const struct group *g = &f->group[f->part[i]];
		uint32_t which = g->sub ? code(&v.book[g->master]) : 0;
		for (int k = 0; k < g->dims; k++, which >>= g->sub) {
			int number = g->book[which & ((1u << g->sub) - 1)];
			y[n++] = number ? (int)code(&v.book[number - 1]) : 0;
		}
		if (v.bit > v.end)
			return 0;
	}
	for (int i = 2; i < n; i++) {
		int lo = f->low[i], hi = f->high[i], a = y[lo] < 0 ? ~y[lo] : y[lo], b = y[hi] < 0 ? ~y[hi] : y[hi], d = y[i];
		int expected = a + (b - a) * (f->x[i] - f->x[lo]) / (f->x[hi] - f->x[lo]), above = range - expected;
		int room = 2 * (above < expected ? above : expected);
		if (!d) {
			y[i] = ~expected;
			continue;
		}
		y[lo] = a;
		y[hi] = b;
		if (d < room)
			d = d & 1 ? -(d + 1) / 2 : d / 2;
		else if (above <= expected)
			d = above - 1 - d;
		else
			d -= expected;
		y[i] = expected + d;
		if (y[i] < 0 || y[i] >= range)
			return 0;
	}
	return v.bit <= v.end;
}

/* Multiplies the lines by it. Between two points it goes in whole steps, always rounded the same way. */
FAST static void points_use(const struct floor *f, const int *y, const float *level, float *x, int n)
{
	int from = 0, a = y[0] * f->scale;
	for (int i = 1; i <= f->points && from < n; i++) {
		int to = n, b = a;
		if (i < f->points) {
			int k = f->order[i];
			if (y[k] < 0)
				continue;
			to = f->x[k];
			b = y[k] * f->scale;
		}
		int size = to - from, d = b - a, slope = d / size, more = d < 0 ? -1 : 1, rest = (d < 0 ? -d : d) - (d < 0 ? -slope : slope) * size, sum = 0;
		float *p = x + from, *end = x + (to < n ? to : n);
		for (; p < end; p++) {
			*p *= level[a];
			a += slope;
			sum += rest;
			if (sum >= size) {
				sum -= size;
				a += more;
			}
		}
		a = b;
		from = to;
	}
}

/* The floor of the first encoders: a filter that is described by angles. c[0] = how loud it is, then those. 0 = no sound, or damaged */
static int filter_read(const struct floor *f, float *c)
{
	uint32_t loud = get(f->scale), which = loud ? get(width(f->parts)) : f->parts;
	if (which >= f->parts)
		return 0;
	*c++ = (float)(loud * f->offset) / (float)((1u << f->scale) - 1);
	const struct book *b = &v.book[f->part[which]];
	float last = 0;
	for (int n = 0; n < f->points;) {
		uint32_t e = code(b);
		float sum = last;
		if (v.bit > v.end)
			return 0;
		for (uint32_t k = 0; k < b->dims && n < f->points; k++) {
			*c++ = last = number(b, e, k) + sum;
			if (b->sum)
				sum = last;
			n++;
		}
	}
	return 1;
}

static void filter_use(const struct floor *f, float *c, float *x, uint32_t n, int big)
{
	const uint8_t *rise = f->rise[big];
	uint32_t at = 0;
	for (int k = 1; k <= f->points; k++)
		c[k] = 2 * cosine(c[k]);
	for (uint32_t i = 0; i < n; at += i < n ? rise[i] : 0) {
		float w = 2 * sine((float)(f->map - 2 * (int)at) / f->map), p = .5f, q = .5f;
		int k = 1;
		for (; k < f->points; k += 2) {
			q *= c[k] - w;
			p *= c[k + 1] - w;
		}
		if (k == f->points) {
			q *= c[k] - w;
			q *= q;
			p *= p * (4 - w * w);
		} else {
			q *= q * (2 + w);
			p *= p * (2 - w);
		}
		w = power((c[0] / root(p + q) - f->offset) * .115129255f);
		do
			x[i++] *= w;
		while (i < n && !rise[i]);
	}
}

/* Both channels from the louder one and the difference to it */
FAST static void uncouple(float *m, float *a, uint32_t n)
{
	for (; n--; m++, a++) {
		float x = *m, y = *a, d = x > 0 ? y : -y;
		if (y > 0) {
			*a = x - d;
		} else {
			*a = x;
			*m = x + d;
		}
	}
}

/* The size of the window of a packet that begins with this byte, 0 = it is no sound */
static uint32_t window(uint8_t b)
{
	uint32_t mode = b >> 1 & ((1u << v.mode_bits) - 1);
	return b & 1 || mode >= v.modes ? 0 : v.size[v.mode[mode] >> 7];
}

/* The spectrum of the packet: x[] is where that of each channel goes. What is damaged is left out. */
static void spectrum(float *const *x, uint32_t lines)
{
	float level[256]; /* of the points: 140 dB. Made in no time, while there is no room to keep it */
	union { int y[POINTS]; float c[POINTS]; } u[2];
	int on[2] = { 0, 0 }, any = 0;
	uint8_t mode = v.mode[get(1 + (int)v.mode_bits) >> 1];
	const struct map *m = &v.map[mode & 127];
	if (mode & 128)
		get(2); /* the sizes of the windows beside it: those are known */
	for (uint32_t c = 0; c < song.channels; c++) {
		const struct floor *f = &v.floor[m->floor[c]];
		any |= on[c] = f->kind ? points_read(f, u[c].y) : filter_read(f, u[c].c);
		memset(x[c], 0, lines * sizeof(float));
	}
	if (!any)
		return;
	int with[2] = { m->couple ? any : on[0], m->couple ? any : on[1] };
	if (m->apart) {
		int k = m->first;
		residue(&v.residue[m->residue[k]], x + k, with + k, 1, lines);
		residue(&v.residue[m->residue[!k]], x + !k, with + !k, 1, lines);
	} else {
		if (v.residue[m->residue[0]].kind == 2) /* they are one there */
			with[0] |= with[song.channels - 1];
		residue(&v.residue[m->residue[0]], x, with, song.channels, lines);
	}
	if (m->couple)
		uncouple(x[m->couple - 1], x[2 - m->couple], lines);
	for (int i = 255; i >= 0; i--)
		level[i] = i == 255 ? 1 : i > 239 ? level[i + 1] * .938979986f : level[i + 16] * .365174127f;
	for (uint32_t c = 0; c < song.channels; c++) {
		const struct floor *f = &v.floor[m->floor[c]];
		if (!on[c])
			memset(x[c], 0, lines * sizeof(float));
		else if (f->kind)
			points_use(f, u[c].y, level, x[c], (int)lines);
		else
			filter_use(f, u[c].c, x[c], lines, mode >> 7);
	}
}

/* ---------- pages and packets ---------- */

/* Arrays, as the linker puts texts in quotes where they always take memory, not only while a song of this kind plays */
static const char magic[] = "OggS", vorbis[] = "\1vorbis", key[2][8] = { "TITLE=", "ARTIST=" };

/* What the head of a page says: its length, 0 = it is none, -1 = perhaps, but not all of it is there */
static int head(const uint8_t *p, uint32_t have, struct page *g)
{
	for (uint32_t i = 0; i < 5; i++) /* the version, 0, too */
		if (i == have)
			return -1;
		else if (p[i] != magic[i])
			return 0;
	if (have < 27 || have < 27u + p[26])
		return -1;
	g->flags = p[5];
	g->segs = p[26];
	__builtin_memcpy(&g->ends, p + 6, 8);
	g->ends = g->ends >> 62 ? -1 : g->ends >> v.halved; /* so large only when damaged */
	g->serial = le32(p + 14);
	g->number = le32(p + 18);
	g->size = 27u + g->segs;
	for (int i = 0; i < g->segs; i++)
		g->size += p[27 + i];
	return g->flags > 7 ? 0 : 27 + g->segs;
}

/* Takes the page with its head at p, now or while the headers are read */
static void turn(const uint8_t *p, const struct page *g)
{
	v.page = *g;
	memcpy(v.lace, p + 27, g->segs);
	v.seg = 0;
	v.last = g->segs - 1;
	while (v.last >= 0 && v.lace[v.last] == 255)
		v.last--;
}

/* Moves the part over another stream's page, or over what is no page at all. 0 = that does not end in what has been read */
static int pass_by(uint8_t *p)
{
	uint32_t n = song.fill - v.part, at = song.pos - song.fill;
	if (n > v.pass)
		n = v.pass;
	if (!v.part && n < v.pass) {
		if (v.pass < song.end - at) {
			song.jump = at + v.pass;
		} else { /* it is the last in the file */
			v.next = song.end;
			v.over = 1;
		}
		v.pass = 0;
		return 0;
	}
	memmove(p + n, p, v.part);
	song_used(n);
	v.pass -= n;
	return n != 0;
}

/* Takes the next bytes of the open page into the part: 255, or fewer if they are its last. 0 = they are not all there yet */
static int add_piece(void)
{
	uint32_t n = v.lace[v.seg];
	if (v.part + n > MOST) { /* no encoder makes so long ones: it is left out */
		song_used(v.part);
		v.part = 0;
		v.torn = 1;
	}
	if (v.part + n > song.fill)
		return 0;
	v.seg++;
	if (v.torn)
		song_used(n);
	else
		v.part += n;
	if (n < 255) {
		v.torn = 0;
		v.whole = v.part;
		v.part = 0;
	}
	return 1;
}

/* What comes behind the open page. 0 = it is not all there yet */
static int next_page(uint8_t *p)
{
	struct page g;
	int n = head(p + v.part, song.fill - v.part, &g);
	if (n < 0)
		return 0;
	if (!n) {
		do
			v.pass++;
		while (v.part + v.pass < song.fill && p[v.part + v.pass] != 'O');
	} else if (g.flags & BEGIN) {
		v.next = song.pos - song.fill + v.part;
		v.over = 1;
	} else if (g.serial != v.serial) {
		v.pass = g.size;
	} else if (v.part && (!(g.flags & GOES_ON) || g.number != v.page.number + 1)) { /* the rest of the packet is missing */
		song_used(v.part);
		v.part = 0;
	} else {
		turn(p + v.part, &g);
		v.torn = !v.part && g.flags & GOES_ON;
		memmove(p + n, p, v.part);
		song_used((uint32_t)n);
	}
	return 1;
}

/* Brings the next packet together in front of song_in[song.at]: its length. 0 = it is not all there yet, or something has to be
 * done before: song.jump, v.over */
static uint32_t packet(void)
{
	int on = 1;
	if (v.part > song.fill) { /* the player has dropped it: on with the next page */
		v.part = v.pass = 0;
		v.seg = v.page.segs;
	}
	while (on && !v.whole && !song.jump && !v.over) {
		uint8_t *p = song_in + song.at;
		on = v.pass ? pass_by(p) : v.seg < v.page.segs ? add_piece() : next_page(p);
	}
	return v.whole;
}

/* Nothing comes any more that could fill a piece */
static int no_more(void) { return v.over || song.pos >= song.end; }

static int vorbis_whole(void) { return !v.sought && (v.at_rest < v.rest_end || (v.made && no_more()) || packet()); }

/* The time of what is heard next: always exact */
static void tell(int64_t t)
{
	song.base = seconds((uint64_t)(t + v.since[v.now]), &song.played);
}

/* Decodes the packet into `rest`. The longest blocks take two calls, one for each channel. The second comes to the same times as the
 * first, for nothing they are made of has changed. */
static void block(void)
{
	float room[LONGEST / 2];
	uint32_t channels = song.channels, first = v.half_done, size = first ? LONGEST : window(song_in[song.at]);
	uint32_t was = v.was / 4, now = size / 4, made = was && now ? was + now : 0;
	int64_t begins = v.pos, ends = begins + made, told = v.page.ends < 0 ? -1 : v.page.ends - v.zero;
	int last = told >= 0 && v.page.flags & END;
	if (!size)
		return;
	if (told >= 0 && (int)v.seg > v.last && (!v.known || !last || told > ends)) { /* what the page says counts */
		ends = told;
		begins = ends - made;
		v.known = 1;
	}
	/* Only blocks that are heard are made, and the one before the first of them */
	int needed = v.known && ends + (size + v.size[1]) / 4 > v.want, heard = needed && v.primed && made;
	if (needed) {
		struct circle o;
		float *x[2] = { room, size == LONGEST ? (float *)v.rest : room + LONGEST / 4 };
		uint32_t all = size == LONGEST && !first ? 1 : channels - first;
		if (!first) {
			v.in = song_in + song.at;
			v.bit = 0;
			v.end = v.whole * 8;
			spectrum(x, size / 2);
		} else { /* its samples come where that was */
			memcpy(room, v.rest, sizeof(room));
			x[1] = room;
		}
		v.half_done = first + all < channels;
		circle(&o, now);
		for (uint32_t c = first; c < first + all; c++)
			transform(x[c], &o);
		if (heard)
			blend(x + first, v.past + first, all, was, &o, v.half_done ? v.side : v.rest + first, v.half_done ? 1 : channels);
		for (uint32_t c = first; c < first + all; c++)
			for (uint32_t i = 0; i < now; i++)
				v.past[c][i] = -x[c][now - 1 - i];
		if (v.half_done)
			return;
		for (uint32_t i = 0; i < made && first; i++)
			v.rest[2 * i] = v.side[i];
	}
	v.pos = last && told < ends ? told : ends; /* the last block is cut off there */
	if (heard) {
		int64_t from = v.want > begins ? v.want - begins : 0, to = v.pos - begins;
		v.rest_begins = begins;
		v.at_rest = (uint32_t)from;
		v.rest_end = (uint32_t)(to > from ? to : from);
	}
	v.primed = needed;
	v.was = size;
}

/* Every piece but the last is full, though some blocks have only 64 samples: the output needs a new one only that much later */
static int vorbis_frame(int16_t *to)
{
	uint32_t channels = song.channels, n = v.made;
	if (v.sought)
		return -1;
	if (v.at_rest == v.rest_end) {
		if (!packet()) {
			if (!no_more())
				return 0;
			v.made = 0;
			return (int)n;
		}
		block();
	}
	uint32_t more = v.rest_end - v.at_rest;
	if (more > PIECE - n)
		more = PIECE - n;
	if (more && !n)
		tell(v.rest_begins + v.at_rest);
	memcpy(to + n * channels, v.rest + v.at_rest * channels, more * channels * sizeof(*to));
	v.at_rest += more;
	n += more;
	if (v.at_rest == v.rest_end) { /* not before: the player stops when nothing is left of the file */
		song_used(v.whole - v.half_done);
		v.whole = v.half_done;
	}
	if (n == PIECE || (n && !song.fill && song.pos >= song.end)) {
		v.made = 0;
		return (int)n;
	}
	v.made = n;
	return -1;
}

/* ---------- the headers ---------- */

/* n bytes of the file from `at` on, by way of song_in. 0 = there are not so many, or reading failed */
static const uint8_t *look(uint32_t at, uint32_t n)
{
	if (v.got < n || at - v.from > v.got - n) {
		UINT br = 0;
		v.from = at & ~511u;
		v.got = 0;
		if (f_lseek(&song_file, v.from) != FR_OK || f_read(&song_file, song_in, INBUF, &br) != FR_OK)
			return 0;
		wdt_feed();
		v.got = br;
		if (br < n || at - v.from > br - n)
			return 0;
	}
	return song_in + (at - v.from);
}

/* Goes to the page at that place: 0 = there is none. Its mark is looked at first: if other bytes were taken for the length of a head, that might not
 * be in song_in any more, and last_page(), which comes from behind, would read anew for each sector then */
static int page_at(uint32_t at)
{
	struct page g;
	const uint8_t *p = look(at, 27);
	if (!p || !head(p, 27, &g) || !(p = look(at, 27u + p[26])) || head(p, 27u + p[26], &g) <= 0)
		return 0;
	g.at = at;
	turn(p, &g);
	return 1;
}

/* Goes to the first page from there on. There is one, unless the file is damaged: none is longer than 65307 bytes. */
static int page_from(uint32_t at)
{
	const uint8_t *p;
	for (uint32_t n = 0; n < 70000 && (p = look(at, 5)); n++, at++)
		if (*p == 'O' && page_at(at))
			return 1;
	return 0;
}

/* To the next part of the packet: 0 = it is over */
static int goes_on(void)
{
	while (!v.left && !v.done) {
		while (v.seg == v.page.segs || v.page.serial != v.serial) {
			if (!page_at(v.page.at + v.page.size)) {
				v.lack = v.done = 1;
				return 0;
			}
			v.at = v.page.at + 27 + v.page.segs;
		}
		v.left = v.lace[v.seg++];
		v.done = v.left < 255;
	}
	return v.left != 0;
}

static uint32_t byte(void)
{
	const uint8_t *p = !v.lack && goes_on() ? look(v.at++, 1) : 0;
	if (!p) {
		v.lack = 1;
		return 0;
	}
	v.left--;
	return *p;
}

static uint32_t bits(int n) /* 0 to 24 */
{
	for (; v.have < n; v.have += 8)
		v.bits |= byte() << v.have;
	uint32_t w = v.bits & ((1u << n) - 1);
	v.bits >>= n;
	v.have -= n;
	return w;
}

static uint32_t bits32(void)
{
	uint32_t low = bits(16);
	return low | bits(16) << 16;
}

/* The next packet has to be this header */
static int header(uint32_t number)
{
	for (; goes_on(); v.left = 0) /* the rest of the one before */
		v.at += v.left;
	v.done = v.lack = v.have = 0;
	v.bits = 0;
	uint32_t good = byte() == number;
	for (int i = 0; i < 6; i++)
		good &= byte() == (uint8_t)vorbis[1 + i];
	return good != 0;
}

/* A picture can take hundreds of pages. As many as are sure to belong to it, if they are all as long as this one, are passed over at
 * once: whether they are, the number of the page where that leads to tells. Returns the bytes in them. */
static uint32_t leap(uint32_t n)
{
	struct page g = v.page;
	uint32_t body = 255u * g.segs;
	if (body && g.size == 27 + g.segs + body)
		for (uint32_t k = n / body; k > 1; k /= 2) {
			uint32_t to = g.at + k * g.size;
			if (to > g.at && page_at(to) && v.page.serial == g.serial && v.page.number == g.number + k && v.page.flags & GOES_ON) {
				v.at = to + 27 + v.page.segs;
				return (k - 1) * body;
			}
		}
	v.page = g;
	v.seg = g.segs;
	return 0;
}

static void skip(uint32_t n)
{
	while (n && goes_on()) {
		uint32_t k = n < v.left ? n : v.left;
		v.at += k;
		v.left -= k;
		n -= k;
		if (!v.left && !v.done && v.seg == v.page.segs)
			n -= leap(n);
	}
}

/* Title and artist */
static void comments(void)
{
	skip(bits32()); /* who made it */
	uint32_t n = bits32();
	for (n = n < 20000 ? n : 20000; n && !v.lack; n--) { /* a longer list is damaged */
		char t[sizeof(player_title) + 8];
		uint32_t len = bits32(), k = 0;
		for (; k < len && k < sizeof(t); k++)
			t[k] = (char)byte();
		skip(len - k);
		for (int artist = 0; artist < 2; artist++) {
			const char *name = key[artist];
			uint32_t i = 0;
			while (i < k && name[i] && (t[i] >= 'a' && t[i] <= 'z' ? t[i] - 32 : t[i]) == name[i])
				i++;
			char *to = artist ? player_artist : player_title;
			if (!name[i] && !*to && !v.now) /* later ones would not be shown */
				tag_text(to, artist ? sizeof(player_artist) : sizeof(player_title), (const uint8_t *)t + i, k - i);
		}
	}
}

/* n bytes of memory that stay as long as the stream. 0 = there is no room */
static void *room_for(uint32_t n)
{
	n = (n + 3) & ~3u;
	for (int i = 0; i < 4; i++)
		if ((uint32_t)(v.room[i].end - v.room[i].at) >= n) {
			v.room[i].at += n;
			return v.room[i].at - n;
		}
	return 0;
}

static float value32(void)
{
	uint32_t w = bits32();
	int e = (int)(w >> 21 & 0x3ff) - 788;
	float x = (float)(w & 0x1fffff);
	union { uint32_t u; float f; } two = { (uint32_t)((e > 100 ? 100 : e < -100 ? -100 : e) + 127) << 23 };
	return w >> 31 ? -x * two.f : x * two.f;
}

/* The codes of a book: how many, 0 = damaged, or there is no room. Each entry gets the lowest code that is still free. What is free is
 * at most one branch at each depth, and the deeper ones come first: so where an entry belongs among those that are there already is
 * known at once. */
static uint32_t codes_open(struct book *b, uint32_t entries)
{
	int16_t gap[33]; /* so many codes come before the free branch at that depth, -1 = there is none */
	int widest = 0, len = 0, open = 0;
	uint32_t ordered = bits(1), sparse = ordered ? 0 : bits(1), left = 0, n = 0, c = 0;
	for (int i = 1; i < 4; i++)
		if (v.room[i].end - v.room[i].at > v.room[widest].end - v.room[widest].at)
			widest = i;
	uint8_t *to = v.room[widest].at;
	uint32_t size = b->wide ? 3 : 2, most = (uint32_t)(v.room[widest].end - to) / size;
	memset(gap, 0xff, sizeof(gap));
	gap[0] = 0;
	if (ordered)
		len = (int)bits(5);
	for (uint32_t e = 0; e < entries; e++) {
		if (e % 256 == 0)
			wdt_feed();
		if (ordered) {
			for (; !left && len < 32; len++)
				left = bits(width(entries - e));
			if (!left || left > entries - e)
				return 0;
			left--;
		} else {
			len = !sparse || bits(1) ? (int)bits(5) + 1 : 0;
		}
		if (!len)
			continue;
		int depth = len;
		while (depth >= 0 && gap[depth] < 0)
			depth--;
		if (depth < 0 || n + 1 >= most || v.lack)
			return 0;
		uint32_t at = (uint32_t)gap[depth];
		gap[depth] = -1;
		for (int i = 0; i < depth; i++)
			gap[i] = (int16_t)(gap[i] + (gap[i] >= 0));
		for (int i = depth + 1; i <= len; i++)
			gap[i] = (int16_t)(at + 1);
		memmove(to + (at + 1) * size, to + at * size, (n++ - at) * size);
		c = e << 5 | (uint32_t)(len - 1);
		memcpy(to + at * size, &c, size);
	}
	for (int i = 0; i < 33; i++)
		open |= gap[i] >= 0;
	if (n < 2 && !(c & 31) && most > 1) { /* a single one has a code of one bit, whatever that is */
		memcpy(to, &c, size);
		memcpy(to + size, &c, size);
		n = 2;
	} else if (open) {
		return 0;
	}
	b->code = to;
	v.room[widest].at += (n * size + 3) & ~3u;
	return n;
}

static int book_open(struct book *b)
{
	if (bits(24) != 0x564342)
		return 0;
	b->dims = (uint16_t)bits(16);
	uint32_t entries = bits(24), n = 1;
	if (!b->dims || !entries || entries > 65536)
		return 0;
	b->wide = entries > 2048;
	b->count = (uint16_t)codes_open(b, entries);
	uint32_t kind = bits(4);
	b->each = b->sum = 0;
	b->value = 0;
	if (!b->count || !kind)
		return b->count && !v.lack;
	float low = value32(), step = value32();
	int size = (int)bits(4) + 1;
	b->sum = (uint8_t)bits(1);
	b->bytes = size > 8 ? 2 : 1;
	if (kind == 1) {
		for (uint32_t all = 1; all <= entries; n++) { /* the most values of which all combinations are entries */
			all = 1;
			for (uint32_t i = 0; i < b->dims && all <= entries; i++)
				all *= n + 1;
		}
		b->each = (uint16_t)--n;
		float *to = room_for(n * sizeof(float));
		b->value = to;
		for (uint32_t i = 0; i < n && to; i++)
			to[i] = low + step * (float)bits(size);
	} else {
		n = entries * b->dims;
		if (kind > 2 || n / b->dims != entries || n > 40000)
			return 0;
		float *to = room_for(2 * sizeof(float) + n * b->bytes);
		b->value = to;
		if (to) {
			to[0] = low;
			to[1] = step;
		}
		for (uint32_t i = 0; i < n && to; i++)
			if (b->bytes == 1)
				((uint8_t *)(to + 2))[i] = (uint8_t)bits(size);
			else
				((uint16_t *)(to + 2))[i] = (uint16_t)bits(size);
	}
	return b->value && !v.lack;
}

/* For every book a table to begin the search among its codes with, as large as makes sense or as there is room for */
static int tables_open(void)
{
	for (int less = 0; less < 9; less++) {
		uint8_t *was[4];
		uint32_t i = 0;
		wdt_feed();
		for (int k = 0; k < 4; k++)
			was[k] = v.room[k].at;
		for (; i < v.books; i++) {
			struct book *b = &v.book[i];
			int n = width(b->count - 1u) - less;
			b->bits = (uint8_t)(n < 1 ? 1 : n > 10 ? 10 : n);
			uint16_t *first = room_for(2u << b->bits);
			if (!first)
				break;
			b->first = first;
			for (uint32_t k = 0, slot = 0, at = 0; k < b->count; k++) {
				uint32_t last = at + (0xffffffffu >> (code_at(b, k) & 31) >> 1); /* of the numbers that begin with this code */
				while (slot < 1u << b->bits && slot << (32 - b->bits) <= last)
					first[slot++] = (uint16_t)k;
				if (k - first[slot - 1] > 500) /* no encoder makes such books, and the search would take too long */
					return 0;
				at = last + 1;
			}
		}
		if (i == v.books)
			return 1;
		for (int k = 0; k < 4; k++)
			v.room[k].at = was[k];
	}
	return 0;
}

/* The scale of hearing: how high a tone seems to be */
static float bark(float hz)
{
	float a[2] = { .00074f * hz, .0000000185f * hz * hz };
	for (int i = 0; i < 2; i++) { /* arc tangent: of a quarter of the angle, as a series */
		float x = a[i];
		for (int k = 0; k < 2; k++)
			x /= 1 + root(1 + x * x);
		float s = 1, xx = x * x;
		for (int k = 15; k > 1; k -= 2)
			s = 1.f / (float)(k - 2) - xx * (k == 15 ? 1.f / 15 : s);
		a[i] = 4 * x * s;
	}
	return 13.1f * a[0] + 2.24f * a[1] + .0001f * hz;
}

static int filter_open(struct floor *f)
{
	f->points = (uint8_t)bits(8);
	f->rate = (uint16_t)bits(16);
	f->map = (uint16_t)bits(16);
	f->scale = (uint8_t)bits(6);
	f->offset = (uint8_t)bits(8);
	f->parts = (uint8_t)(bits(4) + 1);
	uint8_t *part = room_for(f->parts);
	f->rise[0] = f->rise[1] = 0;
	if (!part || !f->points || f->points >= POINTS || !f->rate || !f->map || !f->scale || f->scale > 24)
		return 0;
	f->part = part;
	for (int i = 0; i < f->parts; i++) {
		part[i] = (uint8_t)bits(8);
		if (part[i] >= v.books || !v.book[part[i]].value)
			return 0;
	}
	return 1;
}

/* The filter is to be used with blocks of that size */
static int filter_for(struct floor *f, uint32_t big)
{
	uint32_t n = v.size[big] / 2, before = 0;
	uint8_t *rise = room_for(n);
	if (!rise)
		return 0;
	f->rise[big] = rise;
	for (uint32_t i = 0; i < n; i++) {
		uint32_t at = (uint32_t)(bark((float)f->rate * (float)i / (float)(2 * n << v.halved)) * ((float)f->map / bark((float)f->rate / 2)));
		at = at < f->map ? at : f->map - 1u;
		if (at - before > 255)
			return 0;
		rise[i] = (uint8_t)(at - before);
		before = at;
	}
	wdt_feed();
	return 1;
}

/* Which of the n points at x is the first, the second and so on from the left, and the nearest two around each among those that came before it. 0 = two are at
 * the same place */
static int points_sort(const uint16_t *x, uint8_t *order, uint32_t n)
{
	for (uint32_t i = 0; i < n; i++) {
		uint32_t before = 0, lo = 0, hi = 1;
		for (uint32_t k = 0; k < n; k++) {
			if (k != i && x[k] == x[i])
				return 0;
			before += x[k] < x[i];
			if (k < i && x[k] < x[i] && x[k] > x[lo])
				lo = k;
			if (k < i && x[k] > x[i] && x[k] < x[hi])
				hi = k;
		}
		order[before] = (uint8_t)i;
		order[n + i] = (uint8_t)lo;
		order[2 * n + i] = (uint8_t)hi;
	}
	return 1;
}

static int floor_open(struct floor *f)
{
	uint32_t kind = bits(16), groups = 0, n = 2;
	f->kind = kind != 0;
	if (!kind)
		return filter_open(f);
	f->parts = (uint8_t)bits(5);
	uint8_t *part = room_for(f->parts);
	if (kind != 1 || !part)
		return 0;
	f->part = part;
	for (int i = 0; i < f->parts; i++) {
		part[i] = (uint8_t)bits(4);
		if (part[i] >= groups)
			groups = part[i] + 1u;
	}
	struct group *g = room_for(groups * sizeof(*g));
	if (!g)
		return 0;
	f->group = g;
	for (; groups--; g++) {
		g->dims = (uint8_t)(bits(3) + 1);
		g->sub = (uint8_t)bits(2);
		g->master = g->sub ? (uint8_t)bits(8) : 0;
		if (g->master >= v.books)
			return 0;
		for (int i = 0; i < 1 << g->sub; i++)
			if ((g->book[i] = (uint8_t)bits(8)) > v.books)
				return 0;
	}
	f->scale = (uint8_t)(bits(2) + 1);
	int size = (int)bits(4);
	for (int i = 0; i < f->parts; i++)
		n += f->group[part[i]].dims;
	uint16_t *x = room_for(2 * n);
	uint8_t *other = room_for(3 * n);
	if (n > POINTS || !x || !other)
		return 0;
	f->points = (uint8_t)n;
	f->x = x;
	f->order = other;
	f->low = other + n;
	f->high = other + 2 * n;
	x[0] = 0;
	x[1] = (uint16_t)(1u << size);
	for (uint32_t i = 2; i < n; i++)
		x[i] = (uint16_t)bits(size);
	return points_sort(x, other, n);
}

static int residue_open(struct residue *r)
{
	uint8_t stages[64];
	uint32_t kind = bits(16);
	r->kind = (uint8_t)kind;
	r->begin = bits(24);
	r->end = bits(24);
	r->part = bits(24) + 1;
	r->classes = (uint8_t)(bits(6) + 1);
	r->classbook = (uint8_t)bits(8);
	r->stages = 0;
	uint8_t *book = room_for(r->classes * 8u);
	uint32_t lines = (v.size[1] << v.halved) / 2 * (kind == 2 ? song.channels : 1);
	if (r->end > lines)
		r->end = lines;
	if (kind > 2 || r->classbook >= v.books || !book || (r->end > r->begin && (r->end - r->begin) / r->part > PARTS))
		return 0;
	r->book = book;
	for (int i = 0; i < r->classes; i++) {
		stages[i] = (uint8_t)bits(3);
		if (bits(1))
			stages[i] = (uint8_t)(stages[i] | bits(5) << 3);
	}
	for (int i = 0; i < 8 * r->classes; i++) {
		book[i] = 0;
		if (!(stages[i / 8] >> (i % 8) & 1))
			continue;
		uint32_t number = bits(8);
		if (number >= v.books || !v.book[number].value || r->part % v.book[number].dims)
			return 0;
		book[i] = (uint8_t)(number + 1);
		if (r->stages <= i % 8)
			r->stages = (uint8_t)(i % 8 + 1);
	}
	return 1;
}

static int map_open(struct map *m)
{
	uint8_t which[2] = { 0, 0 };
	if (bits(16))
		return 0;
	uint32_t parts = bits(1) ? bits(4) + 1 : 1;
	m->couple = 0;
	if (bits(1)) {
		uint32_t steps = bits(8), a, b;
		if (steps || song.channels < 2)
			return 0;
		a = bits(1);
		b = bits(1);
		if (a == b)
			return 0;
		m->couple = (uint8_t)(a + 1);
	}
	if (bits(2))
		return 0;
	for (uint32_t c = 0; c < song.channels && parts > 1; c++)
		which[c] = (uint8_t)bits(4);
	m->apart = which[0] != which[1] && song.channels > 1;
	m->first = which[0] > which[1];
	if (which[0] >= parts || which[1] >= parts)
		return 0;
	for (uint32_t i = 0; i < parts; i++) {
		bits(8);
		uint32_t floor = bits(8), residue = bits(8);
		if (floor >= v.floors || residue >= v.residues)
			return 0;
		for (int c = 0; c < 2; c++)
			if (which[c] == i) {
				m->floor[c] = (uint8_t)floor;
				m->residue[c] = (uint8_t)residue;
			}
	}
	return 1;
}

/* The third header: how the sound is packed. 0 = damaged, or something that is not known here or for which there is no room */
static int setup(void)
{
	if (!header(5))
		return 0;
	v.books = bits(8) + 1;
	v.book = room_for(v.books * sizeof(*v.book));
	if (v.books > 255 || !v.book)
		return 0;
	for (uint32_t i = 0; i < v.books; i++)
		if (!book_open(&v.book[i]))
			return 0;
	for (uint32_t n = bits(6) + 1; n; n--)
		if (bits(16))
			return 0;
	v.floors = bits(6) + 1;
	v.floor = room_for(v.floors * sizeof(*v.floor));
	for (uint32_t i = 0; i < v.floors; i++)
		if (!v.floor || !floor_open(&v.floor[i]))
			return 0;
	v.residues = bits(6) + 1;
	v.residue = room_for(v.residues * sizeof(*v.residue));
	for (uint32_t i = 0; i < v.residues; i++)
		if (!v.residue || !residue_open(&v.residue[i]))
			return 0;
	v.maps = bits(6) + 1;
	v.map = room_for(v.maps * sizeof(*v.map));
	for (uint32_t i = 0; i < v.maps; i++)
		if (!v.map || !map_open(&v.map[i]))
			return 0;
	v.modes = bits(6) + 1;
	v.mode_bits = (uint32_t)width(v.modes - 1);
	for (uint32_t i = 0; i < v.modes; i++) {
		uint32_t big = bits(1), kinds = bits(16) | bits(16), map = bits(8);
		if (kinds || map >= v.maps)
			return 0;
		v.mode[i] = (uint8_t)(big << 7 | map);
		for (uint32_t c = 0; c < song.channels; c++) {
			struct floor *f = &v.floor[v.map[map].floor[c]];
			if (!f->kind && !f->rise[big] && !filter_for(f, big))
				return 0;
		}
	}
	return bits(1) && !v.lack && tables_open();
}

/* ---------- streams ---------- */

/* Memory for what stays between two blocks, and what is needed in one piece comes first: 0 = it is not enough */
static int room_open(void)
{
	uint32_t n = v.size[1] / 4;
	const struct { void *at; uint32_t size; } all[4] = {
		{ song_wide, sizeof(song_wide) }, { codec_more, sizeof(codec_more) }, { codec_mem, sizeof(codec_mem) }, { spare, sizeof(spare) },
	};
	for (int i = 0; i < 4; i++) {
		v.room[i].at = all[i].at;
		v.room[i].end = v.room[i].at + all[i].size;
	}
	int apart = v.size[1] == LONGEST && song.channels > 1;
	v.rest = room_for(2 * n * song.channels * sizeof(int16_t));
	v.side = apart ? room_for(2 * n * sizeof(int16_t)) : 0;
	v.past[0] = room_for(n * sizeof(float));
	v.past[1] = song.channels > 1 ? room_for(n * sizeof(float)) : v.past[0];
	return v.rest && (v.side || !apart) && v.past[0] && v.past[1];
}

/* When the stream begins: the first page that tells the time tells when its last packet ends. 0 = there is no sound */
static int start_open(void)
{
	uint32_t at = v.begin, was = 0, size = 0;
	int64_t made = 0;
	do {
		if (at - v.begin > 1 << 20 || !page_from(at) || v.page.flags & BEGIN)
			return 0;
		at = v.page.at + v.page.size;
		uint32_t to = v.page.at + 27 + v.page.segs, fresh = !(v.page.flags & GOES_ON);
		for (int i = 0; i < v.page.segs && v.page.serial == v.serial; i++) {
			if (fresh) {
				const uint8_t *p = v.lace[i] ? look(to, 1) : 0;
				size = p ? window(*p) : 0;
			}
			to += v.lace[i];
			fresh = v.lace[i] < 255;
			if (fresh && size) {
				made += was ? (was + size) / 4 : 0;
				was = size;
			}
		}
	} while (v.page.serial != v.serial || v.page.ends < 0);
	v.first = v.page.ends - made;
	if (v.first < 0 && v.page.flags & END) /* it is the last one, too: then the end is cut off */
		v.first = 0;
	v.zero = v.first < 0 ? 0 : v.first;
	return 1;
}

#ifdef SIM
__attribute__((weak)) void sim_books(void) { } /* sim.c: as long as the player takes for them */
#endif

/* Reads the headers of the first Vorbis stream among those that begin at the place of the current one. 0 = there is none, or it
 * cannot be played */
static int stream_open(void)
{
	uint32_t at = v.link[v.now], hz = 0;
	v.ready = 0;
	v.alone = 1;
	for (; page_from(at) && v.page.flags & BEGIN; at = v.page.at + v.page.size) {
		const uint8_t *p = look(v.page.at + 27 + v.page.segs, 30);
		if (hz || !p || memcmp(p, vorbis, 7)) {
			v.alone = 0;
			continue;
		}
		hz = le32(p + 12);
		v.serial = v.page.serial;
		for (v.halved = 0; hz > 64000; v.halved++)
			hz /= 2;
		int small = p[28] & 15, big = p[28] >> 4;
		v.size[0] = 1u << small >> v.halved;
		v.size[1] = 1u << big >> v.halved;
		if (le32(p + 7) || !p[11] || p[11] > 2 || !audio_divider(hz) || small < 6 || small > big || big > 13 || v.size[0] < 32 || v.size[1] > LONGEST
				|| (song.hz && song.hz != hz))
			return 0;
		song.hz = hz;
		song.channels = p[11];
		if (!song.kbps && !(p[23] >> 7)) /* what the encoder aimed at */
			song.kbps = le32(p + 20) / 1000;
	}
	v.at = v.page.at + 27 + v.page.segs;
	v.left = 0;
	v.done = 1;
	if (!hz || !room_open() || !header(3))
		return 0;
	comments();
	if (!setup())
		return 0;
#ifdef SIM
	sim_books();
#endif
	v.begin = v.page.at + v.page.size;
	v.limit = 0;
	if (!start_open())
		return 0;
	v.ready = 1;
	return 1;
}

/* Forgets the place in the stream: it goes on with its beginning */
static void restart(void)
{
	song.jump = 0;
	v.page.segs = v.seg = 0;
	v.part = v.whole = v.pass = v.was = 0;
	v.at_rest = v.rest_end = v.made = 0;
	v.torn = v.over = v.primed = 0;
	v.half_done = 0;
	v.known = 1;
	v.pos = v.first - v.zero;
	v.want = 0;
}

/* Goes to the last page of the file that tells the time, or to one of the next stream. 0 = there is none, or it would take too long:
 * a file that was cut off may have only zeros there */
static int last_page(void)
{
	uint32_t t = clock_ms();
	for (uint32_t top = song.end - 26, from; top > v.begin && song.end - top < 1 << 20 && clock_ms() - t < 500; top = from) {
		from = top - v.begin > INBUF - 1024 ? top - (INBUF - 1024) : v.begin;
		look(from, top - from); /* all of it at once */
		for (uint32_t at = top; at-- > from;) {
			const uint8_t *p = look(at, 1);
			if (!p)
				return 0;
			if (*p == 'O' && page_at(at) && (v.page.serial == v.serial ? v.page.ends >= 0 : v.alone))
				return 1;
		}
	}
	return 0;
}

/* Finds the end of the stream, and with that how long it is, from what last_page() has found */
static void measure(int any)
{
	int64_t ends = v.zero;
	if (any && v.page.size < song.end - v.page.at) /* there is something else behind it, a tag perhaps */
		song.end = v.page.at + v.page.size;
	v.limit = song.end;
	if (any && v.page.serial == v.serial) {
		ends = v.page.ends;
	} else if (any) { /* another one follows, and begins somewhere before */
		uint32_t lo = v.begin, hi = v.page.at;
		while (hi - lo > INBUF) {
			uint32_t at = lo + (hi - lo) / 2;
			if (page_from(at) && v.page.at < hi && v.page.serial == v.serial)
				lo = v.page.at;
			else
				hi = at;
		}
		for (; page_from(lo) && v.page.serial == v.serial; lo = v.page.at + v.page.size)
			if (v.page.ends >= 0)
				ends = v.page.ends;
		v.limit = v.page.at;
	}
	v.length = ends - v.zero;
	if (v.length < 0 || v.length / (LONGEST / 4) > v.limit - v.begin) /* not believable */
		v.length = 0;
	if (v.limit == song.end && v.length && song.hz) {
		uint32_t left;
		song.exact = 1;
		player_total_secs = seconds((uint64_t)(v.since[v.now] + v.length), &left);
	}
}

/* Goes to the stream that follows this one there. Those that were found once are remembered. */
static void follow(uint32_t at, int64_t since)
{
	int i = v.now + 1;
	if (i == v.links || v.link[i] != at) {
		if (i == LINKS) /* full: every second one is forgotten, and found again if need be */
			for (i = 0; i < LINKS / 2; i++) {
				v.link[i] = v.link[2 * i];
				v.since[i] = v.since[2 * i];
			}
		v.link[i] = at;
		v.since[i] = since;
		v.links = i + 1;
	}
	v.now = i;
	v.ready = 0;
}

/* Goes to the stream with that time in it, but `most` streams further than is known, if there are so many. 0 = reading failed, -1 = it lies
 * further on */
static int go_to(int64_t want, int most)
{
	int i = v.links - 1;
	while (i && v.since[i] > want)
		i--;
	if (i != v.now) {
		v.now = i;
		v.ready = 0;
	}
	for (;;) {
		if (!v.ready && !stream_open()) {
			if (!v.now || f_error(&song_file))
				return 0;
			song.end = v.link[v.now--]; /* it cannot be played: the song ends before it */
			v.links = v.now + 1;
			continue;
		}
		if (!v.limit)
			measure(last_page());
		if (v.limit == song.end || want < v.since[v.now] + v.length)
			return 1;
		if (!most--)
			return -1;
		follow(v.limit, v.since[v.now] + v.length);
	}
}

/* Goes to the first page of the stream from there on that tells the time, if it begins before `end` */
static int timed_from(uint32_t at, uint32_t end)
{
	for (uint32_t from = at; at < end && at - from < 1 << 20 && page_from(at) && v.page.at < end; at = v.page.at + v.page.size)
		if (v.page.serial == v.serial && v.page.ends >= 0)
			return 1;
	return 0;
}

/* The place of the last page that ends before that time, 0 = there is none. How far into the file that is can only be guessed: looks
 * what time it is there, and guesses again. */
static uint32_t page_before(int64_t goal)
{
	uint32_t lo = v.begin, hi = v.limit, at = 0;
	int64_t from = v.zero, to = v.zero + v.length;
	for (int i = 1; hi > lo && goal >= from && i < 50; i++) {
		uint32_t n = (hi - lo) / 2, early = 2 * v.page.size;
		if (i % 4 && to > from) { /* rather a little too early */
			n = share(hi - lo, (uint64_t)(goal - from), (uint64_t)(to - from));
			n = n > early ? n - early : 0;
		}
		if (timed_from(lo + n, hi) && v.page.ends <= goal) {
			at = v.page.at;
			from = v.page.ends;
			lo = at + v.page.size;
		} else {
			hi = lo + n;
		}
	}
	return at;
}

/* The song goes on at the first packet of a page that ends before the time that is sought, and all is left out until then. Where that is, 0 = reading
 * failed. In a file with many songs each one before it has to be opened, as only then it is known how long that is. So that is done one by one, and the
 * player looks at the buttons in between: until the right one is there frame() has nothing, and vorbis_more() goes on here. */
static uint32_t place(void)
{
	int64_t want = (int64_t)(v.sought - 1) * song.hz;
	uint32_t at, packets = 0;
	v.got = 0; /* something else is in song_in by now */
	int there = go_to(want, 1);
	if (there <= 0)
		return there ? v.begin : 0;
	want -= v.since[v.now];
	at = page_before(want + v.zero);
	if (at && page_at(at)) { /* the last packet that ends there is needed: if it begins earlier, then at or behind the last page with such an end */
		for (int i = 0; i < v.page.segs; i++)
			packets += v.lace[i] < 255;
		if (packets <= (v.page.flags & GOES_ON))
			at = page_before(v.page.ends - 1);
	}
	restart();
	v.want = want;
	v.known = !at;
	v.sought = 0;
	return at ? at : v.begin;
}

static uint32_t vorbis_find(uint32_t t)
{
	v.sought = t + 1;
	uint32_t at = place();
	return at ? at : song.end;
}

static int vorbis_more(void)
{
	if (!v.sought && (!v.over || v.made)) /* that is heard first */
		return 1;
	song.at = song.fill = v.got = 0; /* song_in is needed */
	if (v.sought)
		return (song.jump = place()) != 0;
	if (v.over == 1) { /* the next stream */
		if (v.limit && v.limit != v.next) /* it was taken for a part of this one: the length was wrong */
			song.exact = 0;
		follow(v.next, v.since[v.now] + (v.pos > 0 ? v.pos : 0));
		v.over = 2;
	}
	if (stream_open()) {
		restart();
		song.jump = v.begin;
		return 1;
	}
	if (f_error(&song_file))
		return 0;
	song.end = v.next; /* it cannot be played: the song ends before it */
	v.links = v.now--;
	restart();
	song.jump = song.end;
	return 1;
}

static int vorbis_open(void)
{
	memset(&v, 0, sizeof(v));
	song.end = (uint32_t)f_size(&song_file);
	tag_id3();
	v.link[0] = (uint32_t)f_tell(&song_file);
	v.links = 1;
	if (!page_from(v.link[0]))
		return 0;
	if (!(v.page.flags & BEGIN)) { /* in the middle of a stream: what follows it can be played */
		v.serial = v.page.serial;
		v.alone = 1;
		v.begin = v.page.at;
		measure(last_page());
		if (v.limit == song.end)
			return 0;
		v.link[0] = v.limit;
	}
	if (!stream_open())
		return 0;
	song.start = v.begin;
	/* If others follow in this file a few of them are looked at, for the length. But there is no time for that while the end of another song is heard:
	 * then the length follows from the rate that the encoder aimed at */
	int any = last_page();
	if (!song.follows || !any || v.page.serial == v.serial) {
		measure(any);
		if (!go_to(INT64_MAX, 3))
			return 0;
		uint64_t all = (uint64_t)(v.since[v.now] + v.length);
		if (all)
			song.kbps = share(v.limit - song.start, song.hz, 125 * all);
		if (!go_to(0, 0))
			return 0;
	}
	if (!song.exact && song.kbps)
		player_total_secs = (song.end - song.start) / (song.kbps * 125);
	restart();
	return 1;
}

const struct codec codec_vorbis = { 14600, vorbis_open, vorbis_whole, vorbis_frame, vorbis_find, 1, vorbis_more, 0 };
