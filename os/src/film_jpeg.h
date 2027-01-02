/* Pictures of films, JPEG in the simplest of its forms: from the bits to pixels of any size. Shared by those who show them: mjpeg.c for films
 * that play, and shelf.c, which has less room and needs not be as quick. They say before:
 *   mjpeg       a struct mjpeg (mjpeg.h), and film_more(), which goes on with what it points to
 *   LOOK, LOOK_FIRST, ahead[]  so many bits are looked up at a time, and where: 4 << LOOK bytes for each of two
 *   TILE, TILE_H  as many pixels of the display one unit of a picture may take, across and down. TILE is a multiple of 8
 *   ALSO(JPEG), CONST(JPEG)  where functions and tables go
 *
 * It works on two or four numbers at a time, with the DSP instructions of the processor. On a computer plain C does the same, to the bit. */
#ifndef A02_FILM_JPEG_H
#define A02_FILM_JPEG_H
#include <string.h>
#include "mjpeg.h"
#include "gfx.h"
#include "jpeg_usual.h"

#define FAST __attribute__((optimize("O2"), noinline)) /* each with all the registers for itself */
#define INLINE static inline __attribute__((always_inline))
typedef uint32_t __attribute__((aligned(1), may_alias)) word;
typedef uint16_t __attribute__((aligned(1), may_alias)) half;

/* ---- two numbers of 16 bits, or four of 8, in a word ---- */
#ifdef __arm__
#include <arm_acle.h>
#define TWO(name, code) \
	INLINE uint32_t name(uint32_t a, uint32_t b) { uint32_t r; __asm__(code : "=r"(r) : "r"(a), "r"(b)); return r; }
TWO(times_low, "smulwb %0, %1, %2")
TWO(times_high, "smulwt %0, %1, %2")
TWO(shifted, "lsl.w %0, %1, %2")
TWO(count, "uxtah %0, %1, %2")
TWO(low2, "pkhbt %0, %1, %2, lsl #16")
TWO(high2, "pkhtb %0, %2, %1, asr #16")
TWO(product, "smultt %0, %1, %2")
INLINE uint32_t add2(uint32_t a, uint32_t b) { return (uint32_t)__qadd16((int32_t)a, (int32_t)b); }
INLINE uint32_t sub2(uint32_t a, uint32_t b) { return (uint32_t)__qsub16((int32_t)a, (int32_t)b); }
INLINE uint32_t mean2(uint32_t a, uint32_t b) { return (uint32_t)__shadd16((int32_t)a, (int32_t)b); }
INLINE uint32_t add4(uint32_t a, uint32_t b) { return (uint32_t)__qadd8((int32_t)a, (int32_t)b); }
INLINE uint32_t within2(uint32_t a) { return (uint32_t)__ssat16((int32_t)a, 14); }
INLINE uint32_t masked(uint32_t a, uint32_t m) { uint32_t r; __asm__("and %0, %1, %2" : "=r"(r) : "r"(a), "I"(m)); return r; } /* no register for it */
INLINE uint32_t swapped(uint32_t a) { return __rev16(a); }
INLINE uint32_t any_ff(uint32_t a) { return __uqsub8(a, 0xfefefefe); }
INLINE int32_t both(uint32_t a, uint32_t b, int32_t sum) { return __smlad((int32_t)a, (int32_t)b, sum); }
#else
INLINE int32_t at_most(int32_t v, int32_t most) { return v > most ? most : v < -most - 1 ? -most - 1 : v; }
INLINE int32_t lo(uint32_t a) { return (int16_t)a; }
INLINE int32_t hi(uint32_t a) { return (int16_t)(a >> 16); }
INLINE uint32_t two(int32_t a, int32_t b) { return (uint16_t)a | (uint32_t)b << 16; }
INLINE uint32_t times_low(uint32_t k, uint32_t a) { return (uint32_t)((int64_t)(int32_t)k * lo(a) >> 16); }
INLINE uint32_t times_high(uint32_t k, uint32_t a) { return (uint32_t)((int64_t)(int32_t)k * hi(a) >> 16); }
INLINE uint32_t shifted(uint32_t a, uint32_t by) { return (uint8_t)by > 31 ? 0 : a << (uint8_t)by; }
INLINE uint32_t count(uint32_t a, uint32_t b) { return a + (uint16_t)b; }
INLINE uint32_t low2(uint32_t a, uint32_t b) { return (uint16_t)a | b << 16; }
INLINE uint32_t high2(uint32_t a, uint32_t b) { return a >> 16 | (b & 0xffff0000); }
INLINE uint32_t add2(uint32_t a, uint32_t b) { return two(at_most(lo(a) + lo(b), 32767), at_most(hi(a) + hi(b), 32767)); }
INLINE uint32_t sub2(uint32_t a, uint32_t b) { return two(at_most(lo(a) - lo(b), 32767), at_most(hi(a) - hi(b), 32767)); }
INLINE uint32_t mean2(uint32_t a, uint32_t b) { return two((lo(a) + lo(b)) >> 1, (hi(a) + hi(b)) >> 1); }
INLINE uint32_t add4(uint32_t a, uint32_t b)
{
	uint32_t r = 0;
	for (int i = 0; i < 32; i += 8)
		r |= (uint32_t)(uint8_t)at_most((int8_t)(a >> i) + (int8_t)(b >> i), 127) << i;
	return r;
}
INLINE uint32_t within2(uint32_t a) { return two(at_most(lo(a), 8191), at_most(hi(a), 8191)); }
INLINE uint32_t product(uint32_t a, uint32_t b) { return (uint32_t)(hi(a) * hi(b)); }
INLINE uint32_t masked(uint32_t a, uint32_t m) { return a & m; }
INLINE uint32_t swapped(uint32_t a) { return (a >> 8 & 0xff) | (a << 8 & 0xff00); }
INLINE uint32_t any_ff(uint32_t a) { return (a & 0xff) == 0xff || (a >> 8 & 0xff) == 0xff; }
INLINE int32_t both(uint32_t a, uint32_t b, int32_t sum) { return (int32_t)((uint32_t)sum + (uint32_t)(lo(a) * lo(b)) + (uint32_t)(hi(a) * hi(b))); }
#endif

/* ---- bits ---- */
/* While 8 bits or more are used up. The picture ends at a marker: zeros from there on. */
ALSO(JPEG) static void fill(void)
{
	while (mjpeg.used >= 8) {
		uint32_t b = *mjpeg.p;
		if (b != 0xff)
			mjpeg.p++;
		else if (!mjpeg.p[1])
			mjpeg.p += 2;
		else
			b = 0, mjpeg.over++;
		mjpeg.used -= 8;
		mjpeg.bits |= b << mjpeg.used;
	}
}

/* ---- Huffman codes ---- */
struct code {
	uint32_t sum;       /* of what it was made from; 0 = nothing */
	uint32_t below[18]; /* codes of that length, or shorter, are below this (as the first of 16 bits); the last: all are */
	uint16_t from[17];  /* where they stand among the symbols, less the first of them; all by 16 bits */
	uint8_t symbol[162];
};
static struct code codes[4]; /* two for the first coefficient of a block, two for the others */
/* What the next bits mean: value << 16 | (zeros before it + 1) << 8 | how many of them that is. If it takes more bits than are
 * looked up: RARE, and the length of the code in the upper half. */
static uint32_t ahead_first[2][1 << LOOK_FIRST];
#define LAST (64u << 8) /* the rest of the block is empty */
#define RARE (128u << 8)

ALSO(JPEG) static int32_t value(uint32_t v, uint32_t bits) { return bits && v < 1u << (bits - 1) ? (int32_t)v + 1 - (1 << bits) : (int32_t)v; }

/* counts: how many codes there are of 1 to 16 bits. 0 = that cannot be */
ALSO(JPEG) static int build(int which, const uint8_t *counts, const uint8_t *symbols, uint32_t sum)
{
	struct code *c = &codes[which];
	uint32_t next = 0, n = 0, bits = which < 2 ? LOOK_FIRST : LOOK, *look = which < 2 ? ahead_first[which] : ahead[which & 1];
	if (c->sum == sum)
		return 1;
	c->sum = 0;
	for (uint32_t len = 1; len <= 16; len++) {
		uint32_t step = 0x10000u >> len;
		c->from[len] = (uint16_t)(n - (next >> (16 - len)));
		for (int i = counts[len - 1]; i; i--, next += step) {
			if (n >= sizeof(c->symbol) || next + step > 0x10000)
				return 0;
			uint32_t s = c->symbol[n++] = *symbols++, size = s & 15, left = bits - len;
			for (uint32_t v = 0; len <= bits && v < 1u << left; v++)
				look[(next >> (16 - bits)) + v] = size > left ? RARE | len << 16 :
					(uint32_t)value(v >> (left - size), size) << 16 | (which < 2 ? 0 : s ? ((s >> 4) + 1) << 8 : LAST) | (len + size);
		}
		c->below[len] = next;
		if (len == bits)
			for (uint32_t i = next >> (16 - bits); i < 1u << bits; i++)
				look[i] = RARE | (bits + 1) << 16;
	}
	c->below[17] = ~0u;
	c->sum = sum;
	return 1;
}

/* A code of at least len bits, and the number behind it: as ahead[] has it, but without the length */
ALSO(JPEG) static uint32_t rare(const struct code *c, uint32_t len)
{
	uint32_t now = mjpeg.bits >> 16;
	while (now >= c->below[len])
		len++;
	if (len > 16) {
		mjpeg.over += 100;
		return LAST;
	}
	uint32_t s = c->symbol[(uint16_t)((now >> (16 - len)) + c->from[len])], size = s & 15;
	mjpeg.bits <<= len;
	mjpeg.used += len;
	fill();
	now = mjpeg.bits >> 16 >> (16 - size);
	mjpeg.bits <<= size;
	mjpeg.used += size;
	return (uint32_t)value(now, size) << 16 | (s ? ((s >> 4) + 1) << 8 : LAST);
}

/* What pictures without tables of their own use (jpeg_usual.h). all: in place of those there are, too; otherwise only where there are
 * none, as in a damaged picture. */
ALSO(JPEG) static void build_usual(int all)
{
	uint8_t s[162];
	for (int t = 0; t < 4; t++) {
		if (codes[t].sum == 1 || (codes[t].sum && !all))
			continue;
		usual_symbols(t, s);
		build(t, usual_counts[t], s, 1);
	}
}

/* ---- the picture ---- */
struct part {
	uint8_t id, n[2];  /* blocks of it in a unit, both ways */
	uint8_t q, dc, ac; /* its tables */
	uint8_t keep[2];   /* how many coefficients the pixels take that are wanted, across and down the display */
	uint8_t even;      /* they are as many as the pixels of a block then: 8, 4 or 2 */
	int32_t before;    /* the first coefficient of the block before */
	uint32_t put[64];  /* factor << 16 | place in the block */
};
static struct {
	int parts, every;  /* units between two marks to find the way again; 0 = none */
	int turned;
	int even;          /* all parts are */
	int rows, left;    /* rows of units so far; units until the next mark */
	uint8_t q[4][64];
	struct part part[3];
	int blocks;        /* in a unit, one after the other: their part, where in the unit they are, and where in tile[] */
	struct { uint8_t part, x, y; int16_t at; } block[16];
	/* where in the unit each of its pixels on the display is, and the middle of every two: block << 8 | eighths of a pixel */
	uint16_t place[2][TILE], mid[2][TILE / 2];
} pic;
/* The unit in work as it will lie on the display: the brightness, and below it the two colours side by side. 0 is the middle;
 * 6 bits are behind the point. */
static int16_t tile[TILE_H + TILE_H / 2][TILE];

/* Puts together the next block. Returns the number of its last coefficient. */
FAST ALSO(JPEG) static int block(struct part *part, int16_t *c)
{
	const uint32_t *look = ahead[part->ac], *put = part->put;
	for (word *w = (word *)c; w < (word *)c + 32; w += 4)
		w[0] = w[1] = w[2] = w[3] = 0;
	uint32_t bits = mjpeg.bits, used = mjpeg.used, e = ahead_first[part->dc][bits >> (32 - LOOK_FIRST)];
	const uint8_t *p = mjpeg.p;
	if (__builtin_expect(e & RARE, 0)) {
		e = rare(&codes[part->dc], e >> 16);
		p = mjpeg.p, bits = mjpeg.bits, used = mjpeg.used;
	} else {
		bits = shifted(bits, e);
		used += (uint8_t)e;
	}
	part->before = (int16_t)(part->before + ((int32_t)e >> 16));
	goto first;
	for (;;) {
		e = look[bits >> (32 - LOOK)];
		bits = shifted(bits, e);
		used = count(used, e); /* above its lowest 8 bits: the number of the coefficient */
first:
		if (used & 16) {
			uint32_t w = *(const half *)p;
			if (__builtin_expect(any_ff(w), 0)) {
				mjpeg.p = p, mjpeg.bits = bits, mjpeg.used = (uint8_t)used;
				fill();
				p = mjpeg.p, bits = mjpeg.bits, used = (used & ~255u) + mjpeg.used;
			} else {
				p += 2;
				used -= 16;
				bits |= shifted(swapped(w), used);
			}
		}
		if (__builtin_expect(used >= 63 << 8, 0)) {
			if (used < RARE)
				break;
			mjpeg.p = p, mjpeg.bits = bits, mjpeg.used = (uint8_t)used;
			e = rare(&codes[2 + part->ac], e >> 16);
			p = mjpeg.p, bits = mjpeg.bits, used = ((used - RARE) & ~255u) + (e & 0xff00) + mjpeg.used;
			goto first;
		}
		uint32_t to = put[used >> 8];
		*(int16_t *)(void *)((char *)c + (uint16_t)to) = (int16_t)((int32_t)product(e, to) >> 3);
	}
	mjpeg.p = p, mjpeg.bits = bits, mjpeg.used = (uint8_t)used;
	c[0] = (int16_t)((part->before * ((int32_t)put[0] >> 16) >> 3) + 32);
	if (used >= 64 << 8)
		return (int)(used >> 8) - 64;
	*(int16_t *)(void *)((char *)c + (uint16_t)put[63]) = (int16_t)((int32_t)product(e, put[63]) >> 3);
	return 63;
}

/* For pictures in any other size: the wave of each coefficient, at every eighth of a pixel */
static int16_t wave[65][8];

ALSO(JPEG) static void make_waves(void)
{
	float c[128];
	c[0] = 1, c[1] = 0.998795456f;
	for (int i = 2; i < 128; i++)
		c[i] = 2 * c[1] * c[i - 1] - c[i - 2];
	for (int i = 0; i < 65; i++)
		for (int k = 0; k < 8; k++)
			wave[i][k] = (int16_t)(k ? 4096 * c[i * k & 127] / c[4 * k] : 4096);
}

/* Coefficients to those pixels that are wanted: more than the file has, or fewer. Of the unit's w x h places it fills in those that
 * are in block x, y of the part. */
FAST ALSO(JPEG) static void sample(const struct part *part, const int16_t *c, int last, const uint16_t *across, int w, int x,
	const uint16_t *down, int h, int y, int16_t *to)
{
	int most = last < 3 ? 2 : last < 10 ? 4 : 8, m = part->keep[0] < most ? part->keep[0] : most, n = part->keep[1] < most ? part->keep[1] : most;
	uint32_t row[4];
	while (w && *across >> 8 != x)
		w--, across++, to++;
	while (w && across[w - 1] >> 8 != x)
		w--;
	for (; h; h--, down++, to += TILE) {
		if (*down >> 8 != y)
			continue;
		const word *v = (const word *)wave[*down & 255], *from = (const word *)c;
		for (int k = 0; k < m; k += 2) {
			int32_t s[2];
			for (int i = 0; i < 2; i++, from += 4) {
				s[i] = both(from[0], v[0], 2048);
				if (n > 2)
					s[i] = both(from[1], v[1], s[i]);
				if (n > 4)
					s[i] = both(from[2], v[2], both(from[3], v[3], s[i]));
			}
			row[k / 2] = low2((uint32_t)(s[0] >> 12), (uint32_t)(s[1] >> 12));
		}
		for (int i = 0; i < w; i++) {
			v = (const word *)wave[across[i] & 255];
			int32_t s = both(row[0], v[0], 2048);
			if (m > 2)
				s = both(row[1], v[1], s);
			if (m > 4)
				s = both(row[2], v[2], both(row[3], v[3], s));
			to[i] = (int16_t)(s >> 12);
		}
	}
}

/* Four pixels, two and two, of the same colour: to the display's 16 bits. Between the steps that it can show, some of the four are
 * brighter. (Red and blue begin lower: their brightest step is number 31, not 32.) */
INLINE void four(const word *y, uint32_t b, uint32_t r, uint32_t g, uint16_t *to, int line)
{
	uint32_t v = within2(y[0]), w = within2(y[TILE / 2]);
	v = masked(v >> 6, 0x00ff00ff) | masked(w >> 6, 0x00ff00ff) << 8;
	g = add4(add4(v, 0x01030200), g);
	v = add4(v, 0x000402fe);
	b = add4(add4(v, b), b), r = add4(add4(v, r), r);
	v = (masked(r, 0x00f800f8) << 5 | masked(g, 0x00fc00fc)) << 3 | masked(b, 0x00f800f8) >> 3;
	w = masked(r, 0xf800f800) | masked(g, 0xfc00fc00) >> 5 | masked(b, 0xf800f800) >> 11;
	*(word *)to = v ^ 0x84108410;
	*(word *)(to + line) = w ^ 0x84108410;
}

/* Brightness and colour to pixels: two lines */
FAST ALSO(JPEG) static void colour(const word *y, const word *tint, uint16_t *to, int line, int w)
{
	for (; w > 0; w -= 4, y += 2, tint++, to += 4) {
		uint32_t b = tint[0], r = tint[TILE / 4], g = within2(sub2(sub2(0, mean2(mean2(mean2(b, 0), b), 0)), r));
		b = masked(within2(b) >> 6, 0x00ff00ff), r = masked(within2(r) >> 6, 0x00ff00ff), g = masked(g >> 6, 0x00ff00ff);
		b |= b << 8, r |= r << 8, g |= g << 8;
		four(y, low2(b, b), low2(r, r), low2(g, g), to, line);
		if (w > 2)
			four(y + 1, high2(b, b), high2(r, r), high2(g, g), to + 2, line);
	}
}

/* The first pixel of unit u on the way */
ALSO(JPEG) static int edge(const struct way *w, int u)
{
	int at = (u * w->unit * w->to + w->of - 1) / (2 * w->of) * 2;
	return at < w->to ? at : w->to;
}

/* blocks: how many there are; v: eighths of a pixel. What is a little outside is a mirror image of the inside. */
ALSO(JPEG) static uint16_t place(int v, int blocks)
{
	int b = v < 0 ? 0 : v >> 6 < blocks ? v >> 6 : blocks - 1;
	v -= b * 64;
	v = v < 0 ? -v : v > 64 ? 128 - v : v;
	return (uint16_t)(b << 8 | (v < 0 ? 0 : v > 64 ? 64 : v));
}

/* Goes to unit u. which: 0 along the lines, 1 down */
ALSO(JPEG) static void aim(int which, int u)
{
	struct way *w = &mjpeg.way[which];
	int from = edge(w, u), end = edge(w, u + 1), blocks = pic.part[1].n[which], zero = u * w->unit * 8;
	w->n = end - from;
	w->pos = w->at + (w->back ? w->to - end : from);
	w->skip = w->back && pic.part[0].even ? pic.part[0].n[which] * pic.part[0].keep[which ^ pic.turned] - w->n : 0;
	for (int i = 0; i < w->n && !pic.even; i++) {
		int t = w->back ? end - 1 - i : from + i;
		pic.place[which][i] = place((2 * t + 1) * 4 * w->of / w->to - zero, w->unit / 8);
		if (!(i & 1))
			pic.mid[which][i / 2] = place((((t & ~1) + 1) * 8 * w->of / w->to - zero) * blocks * 8 / w->unit, blocks);
	}
}

/* The bits begin anew here, and with them what is only told as a difference. */
ALSO(JPEG) static void restart(void)
{
	mjpeg.bits = 0, mjpeg.used = 32, mjpeg.over = 0;
	pic.left = pic.every;
	for (int i = 0; i < pic.parts; i++)
		pic.part[i].before = 0;
	if (mjpeg.p > mjpeg.safe)
		film_more();
	fill();
}

/* A mark to find the way again: what came before does not matter from here on. */
ALSO(JPEG) static void mark(void)
{
	const uint8_t *p = mjpeg.p;
	for (int i = 0; i < BLOCK_MOST - 1; i++, p++)
		if (p[0] == 0xff && p[1] >= 0xd0 && p[1] < 0xd8) {
			mjpeg.p = p + 2;
			break;
		}
	restart();
}

static const uint8_t zigzag[64] CONST(JPEG) = {
	0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28,
	35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63 };

/* The size of a picture and how its parts are put together. 0 = not in a way that is known here */
ALSO(JPEG) static int shape(int w, int h, int parts)
{
	struct part *a = pic.part, *b = a + 1;
	if (w < 1 || h < 1 || w > 4096 || h > 4096)
		return 0;
	pic.parts = parts;
	if (parts == 1)
		b->n[0] = b->n[1] = 1;
	else if (b->n[0] != a[2].n[0] || b->n[1] != a[2].n[1])
		return 0;
	if (!b->n[0] || !b->n[1] || b->n[0] > a->n[0] || b->n[1] > a->n[1] || a->n[0] > 4 || a->n[1] > 4 ||
		a->n[0] * a->n[1] + 2 * b->n[0] * b->n[1] > (int)(sizeof(pic.block) / sizeof(pic.block[0])))
		return 0;
	for (int k = 0; k < 2; k++) {
		struct way *way = &mjpeg.way[k];
		int of = k ? h : w, unit = a->n[k] * 8;
		mjpeg.stale |= way->of != of || way->unit != unit;
		way->of = of, way->unit = unit;
	}
	return 1;
}

/* Tables: what the coefficients are multiplied with. 0 = damaged */
ALSO(JPEG) static int factors(const uint8_t *p, const uint8_t *end)
{
	for (; end - p >= 65; p += 65) {
		if (*p > 3)
			return 0;
		if (memcmp(pic.q[*p], p + 1, 64))
			memcpy(pic.q[*p], p + 1, 64), mjpeg.stale = 1;
	}
	return 1;
}

/* The same for codes */
ALSO(JPEG) static int code_tables(const uint8_t *p, const uint8_t *end)
{
	for (int n; end - p >= 17; p += 17 + n) {
		uint32_t sum = 2166136261u;
		n = 0;
		for (int i = 1; i < 17; i++)
			n += p[i];
		if ((*p & ~0x11) || end - p < 17 + n)
			return 0;
		for (int i = 1; i < 17 + n; i++)
			sum = (sum ^ p[i]) * 16777619u;
		if (!build(*p >> 3 | (*p & 1), p + 1, p + 17, sum | 2))
			return 0;
	}
	return 1;
}

/* The sizes of its parts, and which factors each takes. Returns how many there are */
ALSO(JPEG) static int parts_at(const uint8_t *p, int parts)
{
	for (struct part *part = pic.part; part < pic.part + parts; part++, p += 3) {
		int packed = parts > 1 ? p[1] : 0x11, across = packed >> 4, down = packed & 15, q = p[2] & 3; /* one alone: whatever it says */
		mjpeg.stale |= part->n[0] != across || part->n[1] != down || part->q != q;
		part->id = p[0], part->n[0] = (uint8_t)across, part->n[1] = (uint8_t)down, part->q = (uint8_t)q;
	}
	return parts;
}

/* Which codes each of them takes. 0 = they are others than those that there are */
ALSO(JPEG) static int codes_at(const uint8_t *p, int parts)
{
	for (struct part *part = pic.part; part < pic.part + parts; part++, p += 2) {
		if (part->id != p[0] || (p[1] & ~0x11))
			return 0;
		part->dc = p[1] >> 4, part->ac = p[1] & 15;
	}
	return 1;
}

/* Reads all that stands before a picture from p on, and returns where that begins. 0 = it is none for this player */
ALSO(JPEG) static const uint8_t *read_head(const uint8_t *p, const uint8_t *end)
{
	int w = 0, h = 0, parts = 0, tables = 0;
	pic.every = 0;
	if (end - p < 4 || p[0] != 0xff || p[1] != 0xd8)
		return 0;
	for (p += 2; end - p >= 4;) {
		int kind = p[1];
		if (*p != 0xff)
			return 0;
		if (kind == 0xff) {
			p++;
			continue;
		}
		const uint8_t *next = p + 2 + (p[2] << 8 | p[3]);
		p += 4;
		if (next < p || next > end)
			return 0;
		if (kind == 0xdb) {
			if (!factors(p, next))
				return 0;
		} else if (kind == 0xc4) {
			if (!code_tables(p, next))
				return 0;
			tables = 1;
		} else if (kind == 0xdd && next - p >= 2) {
			pic.every = p[0] << 8 | p[1];
		} else if (kind == 0xc0 || kind == 0xc1) { /* size and parts */
			if (next - p < 6 || p[0] != 8 || (p[5] != 1 && p[5] != 3) || next - p < 6 + 3 * p[5])
				return 0;
			h = p[1] << 8 | p[2], w = p[3] << 8 | p[4], parts = parts_at(p + 6, p[5]);
		} else if (kind == 0xda) { /* the picture itself */
			if (next - p < 1 + 2 * parts || !parts || *p != parts || !codes_at(p + 1, parts))
				return 0;
			build_usual(!tables);
			return shape(w, h, parts) ? next : 0;
		} else if (kind > 0xc1 && kind < 0xd0) { /* put together in another way */
			return 0;
		}
		p = next;
	}
	return 0;
}

/* Before the first picture of a film, or when something else has been where the tables are. */
ALSO(JPEG) static void forget(void)
{
	memset(&mjpeg, 0, sizeof(mjpeg));
	memset(&pic, 0, sizeof(pic));
	for (int i = 0; i < 4; i++)
		codes[i].sum = 0;
}

/* Their tables are always the same. */
ALSO(JPEG) static void no_head(int w, int h)
{
	factors(usual_q, usual_q + sizeof(usual_q));
	for (int i = 0; i < 3; i++) {
		struct part *part = &pic.part[i];
		part->n[0] = part->n[1] = i ? 1 : 2;
		part->q = part->dc = part->ac = i > 0;
	}
	pic.every = 0;
	build_usual(1);
	shape(w, h, 3);
}
#endif
