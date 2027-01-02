/* How the liquid of liquid.h looks: its drops melt into one body with a soft edge, and one that is alone glows. It is brightest at its surface, where
 * light comes in and wanders through the deep in soft shafts, and at the place where it flows in. Some of its drops carry a spark, so one sees how it
 * moves. For the whole display, on a night ground with a few stars. How it works, and what it costs: docs/dev/liquid.md.
 *
 * All that is needed for a picture lies on the stack, 13 KB of it: so the variables have room for the drops. */
#ifndef A02_LIQUID_LIGHT_H
#define A02_LIQUID_LIGHT_H
#include "liquid.h"
#include "ui.h"

/* ---- four numbers of 8 bits in a word ---- */
#ifdef __arm__
INLINE uint32_t mean4(uint32_t a, uint32_t b) { return __uhadd8(a, b); }
INLINE uint32_t more4(uint32_t a, uint32_t b) { return __uqadd8(a, b); } /* not beyond 255 */
INLINE uint32_t less4(uint32_t a, uint32_t b) { return __uqsub8(a, b); } /* not below 0 */
INLINE uint32_t larger4(uint32_t a, uint32_t b) { return __uqadd8(__uqsub8(a, b), b); }
INLINE uint32_t turned(uint32_t a) { return __rev(a); }
INLINE int byte(int v) { return (int)__usat(v, 8); }
INLINE int below128(int v) { return (int)__usat(v, 7); }
INLINE uint32_t even2(uint32_t a) { return __uxtb16(a); } /* the first and the third, each with 16 bits */
#else
INLINE uint32_t mean4(uint32_t a, uint32_t b) { return (((a ^ b) & 0xfefefefe) >> 1) + (a & b); }
INLINE uint32_t more4(uint32_t a, uint32_t b)
{
	uint32_t r = 0;
	for (int i = 0; i < 32; i += 8) {
		uint32_t v = (a >> i & 255) + (b >> i & 255);
		r |= (v > 255 ? 255 : v) << i;
	}
	return r;
}
INLINE uint32_t less4(uint32_t a, uint32_t b) { return ~more4(~a, b); }
INLINE uint32_t larger4(uint32_t a, uint32_t b) { return more4(less4(a, b), b); }
INLINE uint32_t turned(uint32_t a) { return __builtin_bswap32(a); }
INLINE int byte(int v) { return v < 0 ? 0 : v > 255 ? 255 : v; }
INLINE int below128(int v) { return v < 0 ? 0 : v > 127 ? 127 : v; }
INLINE uint32_t even2(uint32_t a) { return a & 0x00ff00ff; }
#endif
INLINE uint32_t smaller4(uint32_t a, uint32_t b) { return ~larger4(~a, ~b); }
typedef uint32_t __attribute__((aligned(1), may_alias)) four;
#ifndef LIQUID_DRAWS
#define LIQUID_DRAWS /* where the functions lie that make the picture (link.ld) */
#endif

/* ---- the light in each cell, found once for a picture ---- */
struct light {
	uint32_t in[CELLS];  /* how bright the liquid is there, 0 to 255; and (above) how near its surface, 255 = here */
	uint32_t air[CELLS]; /* how much of its light is in the air; and (above) how much of a gap in it is only one between drops */
};
#define DEEPER 22 /* a cell further from the surface */
struct sun { int x, y; }; /* which way the light falls: that of the pull of the earth, 256 long */
struct glow { int x, y, ring, fades; }; /* where it flows in, in cells; and a ring of light that begins there: so far from it, 16 = a cell, and so bright */

/* The cells beyond the walls are like those before them. */
static LIQUID_DRAWS void mirror(uint8_t *c)
{
	for (int l = SIDE; l < CELLS - SIDE; l += SIDE)
		c[l] = c[l + 1], c[l + NX + 1] = c[l + NX];
	memcpy(c, c + SIDE, SIDE);
	memcpy(c + (NY + 1) * SIDE, c + NY * SIDE, SIDE);
}

/* 1 2 1 across and down */
static LIQUID_DRAWS void blur(uint8_t *c)
{
	uint8_t above[SIDE], was;
	mirror(c);
	memcpy(above, c, SIDE);
	for (int l = SIDE; l < CELLS - SIDE; l += SIDE)
		for (int i = 0; i < SIDE; i++) {
			was = c[l + i];
			c[l + i] = (uint8_t)((above[i] + 2 * was + c[l + i + SIDE] + 1) >> 2);
			above[i] = was;
		}
	for (int l = SIDE; l < CELLS - SIDE; l += SIDE)
		for (int i = 1, left = c[l]; i <= NX; i++) {
			was = c[l + i];
			c[l + i] = (uint8_t)((left + 2 * was + c[l + i + 1] + 1) >> 2);
			left = was;
		}
	mirror(c);
}

INLINE int least(int a, int b) { return a < b ? a : b; }
INLINE int most(int a, int b) { return a > b ? a : b; }

/* A turn is 65536, and 16384 is 1 */
static int wave(int t)
{
	int h = t & 32767;
	h = h * (32768 - h) >> 14;
	return t & 32768 ? -h : h;
}

/* How much is in each cell now: in the drawing buffer */
static LIQUID_DRAWS uint16_t *weigh(void)
{
	uint16_t *mass = WORK->mass;
	memset(mass, 0, sizeof(WORK->mass));
	for (const struct drop *a = drop, *end = a + drops; a < end; a++) {
		struct spot s = spot(a->x + TO_MIDDLE, a->y + TO_MIDDLE);
		pair *up = (pair *)(mass + s.n), *low = (pair *)(mass + s.n + SIDE);
		*up = more2(*up, s.top);
		*low = more2(*low, s.low);
	}
	for (int i = 0; i < SIDE; i++)
		more(&mass[SIDE + i], mass[i]), more(&mass[NY * SIDE + i], mass[(NY + 1) * SIDE + i]);
	for (int r = 0; r < CELLS; r += SIDE)
		more(&mass[r + 1], mass[r]), more(&mass[r + NX], mass[r + NX + 1]);
	return mass;
}

/* `moment`: in ms */
static void measure(struct light *l, struct sun sun, struct glow glow, uint32_t moment)
{
	const uint16_t *mass = weigh();
	uint8_t f[CELLS], d[CELLS]; /* how much is around here, blurred: 64 = as much as at the surface, or more; and how far it is to that */
	for (int n = 0; n < CELLS; n++)
		f[n] = (uint8_t)(least(mass[n], HALF) * 41 >> 8);
	mirror(f);
	for (int k = 0; k < 2; k++) /* a gap between two of them is none */
		for (int n = SIDE; n < CELLS - SIDE; n++)
			f[n] = (uint8_t)most(f[n], most(least(f[n - 1], f[n + 1]), least(f[n - SIDE], f[n + SIDE])));
	mirror(f);
	/* each cell is one deeper than the nearest to the surface around it; there, and back */
	memset(d, 255, CELLS);
	for (int n = SIDE + 1; n < CELLS - SIDE - 1; n++)
		d[n] = (uint8_t)(f[n] < 64 ? f[n] * DEEPER / 64
			: least(255, least(least(d[n - 1], d[n - SIDE]) + DEEPER, least(d[n - SIDE - 1], d[n - SIDE + 1]) + DEEPER * 7 / 5)));
	for (int n = CELLS - SIDE - 2; n > SIDE; n--)
		d[n] = (uint8_t)least(d[n], least(least(d[n + 1], d[n + SIDE]) + DEEPER, least(d[n + SIDE - 1], d[n + SIDE + 1]) + DEEPER * 7 / 5));
	for (int k = 0; k < 3; k++)
		blur(d);
	for (int k = 0; k < 2; k++)
		blur(f);

	/* How bright the light is that comes in there, across its way: by halves of a cell from the middle on; and those before it at the end */
	uint8_t shaft[128];
	int t = (int)(moment & 0xfffff);
	for (int i = 0; i < 128; i++) {
		int k = i < 64 ? i : i - 128;
		int w = wave(k * 2100 + t * 9) + wave(k * 3300 - t * 7 + 9000) + wave(k * 1210 + t * 4 + 30000); /* three slow waves: now and then they meet */
		w = most(0, w + 36000) >> 8;
		shaft[i] = (uint8_t)least(255, (w * w >> 8) * w >> 8);
	}
	uint8_t sunk[64];
	for (int i = 0, near = 80 << 8, far = 76 << 8; i < 64; i++) { /* how bright it is without that: fast at first, and then slowly */
		sunk[i] = (uint8_t)(16 + ((near + far) >> 8));
		near -= near / 7;
		far -= far / 40;
	}
	for (int j = 0, n = 0; j < NY + 2; j++)
		for (int i = 0; i < SIDE; i++, n++) {
			int x = 2 * i - SIDE + 1, y = 2 * j - NY - 1, deep = d[n], is = sunk[deep >> 2]; /* from the middle, by halves */
			int at = (x * sun.y - y * sun.x) + (x * sun.x + y * sun.y) * 5 / 16, part = at & 255; /* they come in at a slant */
			at >>= 8;
			at = shaft[at & 127] * (256 - part) + shaft[(at + 1) & 127] * part;
			is += (at * least(deep, 40) >> 14) * most(130, 256 - deep * 3 / 4) >> 9;
			int u = i - 1 - glow.x, v = j - 1 - glow.y, far = (int)g_root((float)(256 * (u * u + v * v)));
			is += most(0, 72 - far) * glow.fades >> 7;
			is += most(0, 52 - __builtin_abs(far - glow.ring)) * glow.fades >> 6;
			l->in[n] = (uint32_t)least(255, is) | (uint32_t)most(0, 255 - deep * 7 / 2) << 16;
			int all = f[n]; /* a root, so that a single drop has some, too */
			int lit = least(40, (int)g_root((float)(all * 40)));
			l->air[n] = (uint32_t)lit | (uint32_t)most(0, all * 3 - 128) << 16;
		}
}

/* ---- the drops as one body, in dots of two pixels ---- */
#define DOTS 64
#define DOWN 80
#define FINE(v) ((uint32_t)(v) * (65536u * 16 * DOTS / (NX * ONE)) >> 16) /* a place in 16ths of a dot */
#define ASIDE 4  /* so many are there beyond the walls, too */
#define ROW ((DOTS + 2 * ASIDE) / 4)
#define OVER 5   /* ..and rows above and below */
struct body { uint32_t row[DOWN + 2 * OVER][ROW]; };
#define SURFACE 28                 /* so much of it is the surface; inside it has about 70 */
#define SOLID (SURFACE + 48)       /* from here on nothing of the surface is to be seen */
#ifndef ALONE
#define ALONE 24
#endif
/* How much of the liquid is at a pixel */
INLINE int body_at(const struct body *b, const struct light *l, int x, int y)
{
	return ((const uint8_t *)b->row[OVER + (y >> 1)])[ASIDE + (x >> 1)] + (int)(l->air[(y * NY / LCD_H + 1) * SIDE + x * NX / LCD_W + 1] >> 16);
}

INLINE uint32_t soft5(uint32_t a, uint32_t b, uint32_t c, uint32_t d, uint32_t e)
{
	uint32_t near = mean4(b, d);
	return mean4(mean4(mean4(a, e), near), mean4(c, near));
}

static LIQUID_DRAWS void melt(struct body *b, const struct light *l)
{
	memset(b, 0, sizeof(*b));
	for (const struct drop *d = drop, *end = d + drops; d < end; d++) {
		int y = (int)FINE(d->y) + (OVER - 1) * 16 + 8, r = y >> 4;
		uint32_t x = FINE(d->x) + ASIDE * 16 - 8, a = x & 15, v = (uint32_t)y & 15;
		uint8_t *p = (uint8_t *)b->row[r] + (x >> 4);
		uint32_t two = 15 + a * 255;
		*(four *)p = more4(*(four *)p, two * (15 - v));
		*(four *)(p + ROW * 4) = more4(*(four *)(p + ROW * 4), two * v);
		int lit = (int)(l->air[((d->y >> BITS) + 1) * SIDE + (d->x >> BITS) + 1] & 63), alone = 130 - lit * lit * 3 / 40;
		if (alone <= 0)
			continue;
		/* few others are here: it becomes larger, up to a small ball */
		uint32_t k = (uint32_t)least(alone * ALONE >> 8, ALONE / 3), shape = (15 - a) | 0x0f0f00 | a << 24, all = 15 * k >> 4;
		p -= ROW * 4 + 1;
		*(four *)p = more4(*(four *)p, shape * ((15 - v) * k >> 4));
		p += ROW * 4;
		*(four *)p = more4(*(four *)p, shape * all);
		p += ROW * 4;
		*(four *)p = more4(*(four *)p, shape * all);
		p += ROW * 4;
		*(four *)p = more4(*(four *)p, shape * (v * k >> 4));
	}
	/* the walls are mirrors */
	for (int r = 0; r < DOWN + 2 * OVER; r++) {
		uint32_t *w = b->row[r];
		w[1] = more4(w[1], turned(w[0]));
		w[0] = turned(w[1]);
		w[ROW - 2] = more4(w[ROW - 2], turned(w[ROW - 1]));
		w[ROW - 1] = turned(w[ROW - 2]);
	}
	for (int k = 0; k < 2 * 4; k++) {
		uint32_t *in = b->row[k & 1 ? OVER + DOWN - 1 - k / 2 : OVER + k / 2], *out = b->row[k & 1 ? OVER + DOWN + k / 2 : OVER - 1 - k / 2];
		for (int i = 0; i < ROW; i++)
			out[i] = in[i] = more4(in[i], out[i]);
	}
	/* soft: 1 2 1, and then 1 2 2 2 1. Across, and down */
	for (int r = 1; r < DOWN + 2 * OVER - 1; r++) {
		uint32_t *w = b->row[r], left = 0, here = w[0], a[ROW + 2];
		for (int i = 0; i < ROW; i++) {
			uint32_t next = i + 1 < ROW ? w[i + 1] : 0;
			a[i + 1] = mean4(mean4(here << 8 | left >> 24, here >> 8 | next << 24), here);
			left = here;
			here = next;
		}
		a[0] = a[ROW + 1] = 0;
		for (int i = 1; i <= ROW; i++)
			w[i - 1] = soft5(a[i] << 16 | a[i - 1] >> 16, a[i] << 8 | a[i - 1] >> 24, a[i], a[i] >> 8 | a[i + 1] << 24, a[i] >> 16 | a[i + 1] << 16);
	}
	for (int i = 0; i < ROW; i++) {
		uint32_t *w = &b->row[1][i], up = w[0], here = w[ROW], a0 = 0, a1 = 0, a2 = 0, a3 = 0;
		for (int r = 2; r < DOWN + 2 * OVER - 1; r++, w += ROW) {
			uint32_t next = w[2 * ROW], a4 = mean4(mean4(up, next), here); /* row r */
			if (r >= 6)
				w[-ROW] = soft5(a0, a1, a2, a3, a4); /* row r - 2 */
			up = here;
			here = next;
			a0 = a1;
			a1 = a2;
			a2 = a3;
			a3 = a4;
		}
	}
}

/* ---- colors: with five more bits for each part, blue, red, green from below, which are evened out by a pattern ---- */
#define APART_ 0x07e0f81fu
struct look {
	uint32_t in[256], halo[64]; /* the liquid from the dark of the deep to white; and what its light adds to the night */
	uint32_t even[4][4], from, to; /* the pattern; the ground above and below */
	int paper; /* a light theme */
};
INLINE uint32_t apart(uint32_t c) { return (c | c << 16) & APART_; }

static const uint32_t part[] = { 1023, 1023 << 11, 2047u << 21 };
static const uint8_t bit[] = { 0, 11, 21 };

static uint32_t between(uint32_t a, uint32_t b, int k) /* 256 = b */
{
	uint32_t r = 0;
	for (int i = 0; i < 3; i++) {
		int x = (int)((a & part[i]) >> bit[i]), y = (int)((b & part[i]) >> bit[i]);
		r |= (uint32_t)(x + ((y - x) * k >> 8)) << bit[i];
	}
	return r;
}

static LIQUID_DRAWS void colors(struct look *look)
{
	static const uint8_t bayer[4][4] = { { 0, 8, 2, 10 }, { 12, 4, 14, 6 }, { 3, 11, 1, 9 }, { 15, 7, 13, 5 } };
	uint32_t white = apart(0xffff) << 5, accent = apart(T->accent) << 5, glow = apart(T->glow) << 5, line = apart(T->line) << 5;
	uint32_t surface = apart(T->surface) << 5;
	look->paper = on_paper();
	look->from = apart(T->bg) << 5;
	look->to = apart(T->bg2) << 5;
	static const uint8_t at[] = { 0, 40, 86, 150, 196, 226, 255 };
	uint32_t stop[7] = { between(surface, look->to, 115), surface, between(line, accent, 56), between(line, accent, 160), accent, glow,
		between(glow, white, 205) };
	if (look->paper) /* by day it is a colored one, and shines white */
		for (int i = 0; i < 7; i++)
			stop[i] = i < 4 ? between(accent, 0, 90 - 30 * i) : between(accent, white, (i - 4) * 90);
	for (int i = 0, z = 0; i < 256; i++) {
		z += i > at[z + 1];
		look->in[i] = between(stop[z], stop[z + 1], (i - at[z]) * 256 / (at[z + 1] - at[z]));
	}
	uint32_t ground = between(look->from, look->to, 128);
	for (int i = 0; i < 64; i++) {
		uint32_t lit = look->paper ? ground : between(ground, accent, i * i * 170 >> 12), more = 0;
		for (int p = 0; p < 3; p++) /* only what is brighter than the ground: so nothing gets too large */
			more |= (lit & part[p]) > (ground & part[p]) ? (lit & part[p]) - (ground & part[p]) : 0;
		look->halo[i] = more;
	}
	for (int i = 0; i < 16; i++) {
		uint32_t d = bayer[i / 4][i % 4] * 2u;
		look->even[i / 4][i % 4] = d | d << 11 | d << 21;
	}
}

/* ---- one strip ---- */
struct knot { uint32_t in, air; }; /* every fourth pixel of a row: struct light there */

/* Returns 0 if nothing of the liquid is near this row of dots. */
static int knots(struct knot *k, const struct light *l, int y)
{
	int at = (y + 1) * NY / 10 + 8, t = at & 15;
	const uint32_t *in = l->in + (at >> 4) * SIDE, *air = l->air + (at >> 4) * SIDE;
	uint32_t v[SIDE], w[SIDE], any = 0;
	for (int i = 0; i < SIDE; i++) {
		v[i] = in[i] * (uint32_t)(16 - t) + in[i + SIDE] * (uint32_t)t;
		w[i] = air[i] * (uint32_t)(16 - t) + air[i + SIDE] * (uint32_t)t;
		any |= w[i];
	}
	if (!any)
		return 0;
	for (at = 8; at <= 16 * NX + 8; at += NX / 2, k++) {
		int c = at >> 4;
		uint32_t h = (uint32_t)at & 15;
		k->in = (v[c] * (16 - h) + v[c + 1] * h) >> 8 & 0x00ff00ff;
		k->air = (w[c] * (16 - h) + w[c + 1] * h) >> 8 & 0x00ff00ff;
	}
	return 1;
}

/* Two pixels from their colors */
INLINE uint32_t both(uint32_t a, uint32_t b)
{
	a = a >> 5 & APART_;
	b = b >> 5 & APART_;
	return ((a | a >> 16) & 0xffff) | (b | b >> 16) << 16;
}
/* At this dot between two knots, for both halves of the word at once */
INLINE uint32_t amid(uint32_t a, uint32_t b, int dot) { return (dot & 1 ? a + 3 * b : 3 * a + b) >> 2 & 0x00ff00ff; }

/* The four pixels of a dot, if they differ only by the pattern: `c`, and in the lower row `d` */
INLINE void dot4(word *to, const uint32_t *e, uint32_t c, uint32_t d)
{
	to[0] = both(c + e[0], c + e[1]);
	to[LCD_W / 2] = both(d + e[4], d + e[5]);
}
/* Near the edge there is more light */
INLINE uint32_t night_at(const struct look *look, uint32_t ground, int glow, int f) { return ground + look->halo[glow + (f * f >> 6)]; }
INLINE uint32_t in_at(const struct look *look, int base, int shine, int f)
{
	int thin = below128(SOLID - f);
	return look->in[byte(base + ((thin * thin >> 3) * shine >> 8))];
}

/* A dot in which the surface is, or nearly. `f`: how much of the liquid is in its four pixels, `glow` in the air there; `is`: struct light */
static void skin(const struct look *look, word *to, uint32_t f, const uint8_t *dot, uint32_t is, int glow, const uint32_t *ground, const uint32_t *e,
	struct sun sun)
{
	int dx = dot[1] - dot[-1], dy = dot[ROW * 4] - dot[-ROW * 4], up = (dx * sun.x + dy * sun.y) * 13 >> 11;
	int steep = least(32, (dx < 0 ? -dx : dx) + (dy < 0 ? -dy : dy)); /* small: only a thin place inside, there is no edge */
	int base = (int)(is & 0xffff), shine = ((int)(is >> 16) * (74 + most(-37, least(62, up))) >> 8) * steep >> 5;
	int edge = less4((SURFACE + 8) * 0x01010101u, f) != 0;
	for (int row = 0; row < 2; row++, f >>= 16, e += 4, to += LCD_W / 2) {
		int f0 = (int)f & 255, f1 = (int)(f >> 8) & 255;
		uint32_t a = in_at(look, base, shine, most(f0, SURFACE)), b = in_at(look, base, shine, most(f1, SURFACE));
		if (edge) { /* some of the night shines through */
			uint32_t part = (uint32_t)byte(least(f0, SURFACE + 8) - (SURFACE - 8)), n = night_at(look, ground[row], glow, least(f0, SURFACE));
			a = ((n >> 5 & APART_) * (16 - part) + (a >> 5 & APART_) * part) >> 4 & APART_;
			part = (uint32_t)byte(least(f1, SURFACE + 8) - (SURFACE - 8)), n = night_at(look, ground[row], glow, least(f1, SURFACE));
			b = ((n >> 5 & APART_) * (16 - part) + (b >> 5 & APART_) * part) >> 4 & APART_;
			a <<= 5, b <<= 5;
		}
		to[0] = both(a + e[0], b + e[1]);
	}
}

static LIQUID_DRAWS void paint(const struct look *look, const struct light *l, const struct body *b, int y0, struct sun sun)
{
	for (int row = 0; row < STRIP_H; row += 2) {
		struct knot knot[33], *k = knot;
		int y = y0 + row;
		word *to = (word *)(void *)&strip[row * LCD_W];
		const uint32_t (*even)[4] = &look->even[y & 2];
		const uint32_t ground[2] = { between(look->from, look->to, y * 256 / LCD_H), between(look->from, look->to, (y + 1) * 256 / LCD_H) };
		uint32_t night[4];
		for (int i = 0; i < 4; i++)
			night[i] = both(ground[i >> 1] + even[i >> 1][(i & 1) * 2], ground[i >> 1] + even[i >> 1][(i & 1) * 2 + 1]);
		if (!knots(knot, l, y)) {
			for (int i = 0; i < LCD_W / 2; i += 2) {
				to[i] = night[0], to[i + 1] = night[1];
				to[i + LCD_W / 2] = night[2], to[i + LCD_W / 2 + 1] = night[3];
			}
			continue;
		}
		const uint32_t *w = &b->row[OVER + y / 2][1];
		for (int i = 0; i < DOTS / 4; i++, w++, k += 2, to += 4) {
			uint32_t left = w[-1] >> 24, here = w[0], right = w[1] << 24, above = w[-ROW], below = w[ROW];
			if (!(here | above | below | left | right)) {
				if (!((k[0].air | k[1].air | k[2].air) & 0xffff)) {
					to[0] = to[2] = night[0], to[1] = to[3] = night[1];
					to[LCD_W / 2] = to[LCD_W / 2 + 2] = night[2], to[LCD_W / 2 + 1] = to[LCD_W / 2 + 3] = night[3];
				} else
					for (int m = 0; m < 4; m++) {
						uint32_t c = look->halo[amid(k[m >> 1].air, k[(m >> 1) + 1].air, m) & 0xffff];
						dot4(to + m, &even[0][(m & 1) * 2], c + ground[0], c + ground[1]);
					}
				continue;
			}
			uint32_t g0 = k[0].air >> 16, g1 = k[1].air >> 16, g2 = k[2].air >> 16;
			uint32_t gap = (3 * g0 + g1) >> 2 | (g0 + 3 * g1) >> 2 << 8 | (3 * g1 + g2) >> 2 << 16 | (g1 + 3 * g2) >> 2 << 24;
			uint32_t solid = SOLID * 0x01010101u - gap;
			if (!(less4(solid, here) | less4(solid, above) | less4(solid, below) | less4(solid, left | 0xffffff00) | less4(solid, right | 0x00ffffff))) {
				for (int m = 0; m < 4; m++) {
					uint32_t c = look->in[amid(k[m >> 1].in, k[(m >> 1) + 1].in, m) & 0xffff];
					dot4(to + m, &even[0][(m & 1) * 2], c, c);
				}
				continue;
			}
			uint32_t f[4];
			for (int row = 0; row < 2; row++) { /* three parts of the nearer dot, one of the other */
				uint32_t v = mean4(mean4(here, row ? below : above), here);
				uint32_t l = mean4(mean4(v << 8 | left, v), v), r = mean4(mean4(v >> 8 | right, v), v);
				l = more4(l, gap);
				r = more4(r, gap);
				uint32_t p = even2(l) | even2(r) << 8, q = even2(l >> 8) | even2(r >> 8) << 8; /* the dots 0 and 2, 1 and 3 */
				if (row) {
					f[0] |= p << 16, f[1] |= q << 16;
					f[2] |= p & 0xffff0000, f[3] |= q & 0xffff0000;
				} else {
					f[0] = p & 0xffff, f[1] = q & 0xffff;
					f[2] = p >> 16, f[3] = q >> 16;
				}
			}
			const uint8_t *dot = (const uint8_t *)w;
			for (int m = 0; m < 4; m++, dot++) {
				const struct knot *n = k + (m >> 1);
				const uint32_t *e = &even[0][(m & 1) * 2];
				int glow = (int)(amid(n[0].air, n[1].air, m) & 0xffff);
				if (!less4(f[m], (SURFACE - 8) * 0x01010101u)) { /* only air */
					uint32_t c = night_at(look, 0, glow, (int)(f[m] & 255));
					dot4(to + m, e, c + ground[0], c + ground[1]);
				} else
					skin(look, to + m, f[m], dot, amid(n[0].in, n[1].in, m), glow, ground, e, sun);
			}
		}
	}
}

/* ---- what shines in it, and behind it ---- */
#define SPARKS 13 /* each of so many drops has one */
#define STARS  30
#define ANY 0x9e3779b1u /* times a small number: anything */
static const uint8_t soft[4][4] = { { 3, 13, 11, 1 }, { 2, 11, 13, 3 }, { 1, 9, 14, 5 }, { 0, 7, 15, 7 } }; /* by the quarter of a pixel it is off */

static __attribute__((noinline)) void add_light(uint16_t *p, uint32_t c, int k) /* c: with its parts apart; k: 16 = nothing but that */
{
	if (k <= 0)
		return;
	uint32_t is = ((apart(*p) * (uint32_t)(16 - k) + c * (uint32_t)k) >> 4) & APART_;
	*p = (uint16_t)(is | is >> 16);
}

static LIQUID_DRAWS void sparks(const struct light *l, const struct body *b, int y0, uint32_t moment)
{
	uint32_t light = apart(T->glow);
	for (int i = 1; i < STARS; i++) {
		uint32_t s = (uint32_t)i * ANY;
		int x = (int)(s >> 25), y = (int)((s >> 8 & 1023) * LCD_H >> 10);
		if ((unsigned)(y - y0) < STRIP_H && !body_at(b, l, x, y))
			add_light(&strip[(y - y0) * LCD_W + x], apart(T->text), 2 + (int)(s >> 4 & 7));
	}
	for (int i = 0; i < drops; i += SPARKS) {
		int y = (int)FINE(drop[i].y) + 2 - y0 * 8, x = (int)FINE(drop[i].x) + 2; /* in eighths of a pixel */
		if (y < -24 || y > (STRIP_H + 2) * 8 || x < 0 || x >= LCD_W * 8)
			continue;
		if (body_at(b, l, x >> 3, least(LCD_H - 1, (y >> 3) + y0)) < SURFACE + 14)
			continue;
		/* it twinkles, each at its own pace; and more where the light is */
		uint32_t s = (uint32_t)i * ANY, t = moment * (3 + (s >> 30)) / 16 + (s >> 12 & 1023);
		int tw = (int)(t & 511), lit = (int)(l->in[((drop[i].y >> BITS) + 1) * SIDE + (drop[i].x >> BITS) + 1] & 255);
		tw = most(0, (tw < 256 ? tw : 511 - tw) - 96) * (24 + lit) >> 10;
		tw = least(16, tw);
		for (int j = 0, u = (x >> 3) - 1, v = (y >> 3) - 1; j < 4; j++, v++) {
			int k = soft[(y >> 1) & 3][j] * tw;
			if (k >= 32 && (unsigned)v < STRIP_H)
				for (int n = 0; n < 4; n++) {
					int a = soft[(x >> 1) & 3][n] * k >> 8;
					if ((unsigned)(u + n) < LCD_W)
						add_light(&strip[v * LCD_W + u + n], light, a);
				}
		}
	}
}
#endif
