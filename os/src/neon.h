/* Figures and signs made of lines of light, as the Clock has them. For a program (app.h) that includes it: the functions are its own. */
#ifndef A02_NEON_H
#define A02_NEON_H
#include <string.h>
#include "ui.h"

#ifdef SIM
void sim_note(const char *s); /* it is on the screen, although it is not made of letters */
#endif

static int paper; /* dark on light: a theme like a printed page. Then the light is a shadow */

/* Everything is drawn with a pen: { x, y, x, y, 0 } is a line, { x, y, from, to, radius } a part of a circle, at least half of it,
 * clockwise and in 64ths of a turn from the right on, and with a radius below 0 both ends of the line are such halves. A figure is 32
 * wide and 64 high, a sign 32 by 32. Behind the figures come the program's own signs: NEON_PEN, and in NEON_FIRST where each begins
 * and the last one ends, counted from PENS on. */
#define PENS 24
static const int8_t pen[][5] = {
	{ 16, 16, 16, 48, -16 },
	{ 9, 10, 20, 0, 0 }, { 20, 0, 20, 64, 0 },
	{ 16, 16, 33, 7, 16 }, { 28, 26, 0, 64, 0 }, { 0, 64, 32, 64, 0 },
	{ 16, 15, 36, 16, 15 }, { 15, 47, 48, 28, 17 },
	{ 23, 0, 0, 45, 0 }, { 0, 45, 32, 45, 0 }, { 23, 0, 23, 64, 0 },
	{ 28, 0, 6, 0, 0 }, { 6, 0, 3, 35, 0 }, { 15, 47, 40, 28, 17 },
	{ 16, 48, 0, 0, 16 }, { 25, 0, 2, 40, 0 },
	{ 0, 0, 32, 0, 0 }, { 32, 0, 10, 64, 0 },
	{ 16, 15, 0, 0, 15 }, { 16, 47, 0, 0, 17 },
	{ 16, 16, 0, 0, 16 }, { 7, 64, 30, 24, 0 },
	{ 3, 21, 3, 21, 0 }, { 3, 45, 3, 45, 0 }, /* : */
	NEON_PEN };
static const uint8_t first[] = { 0, 1, 3, 6, 8, 11, 14, 16, 18, 20, 22, NEON_FIRST };
enum { COLON = 10, SIGNS };

/* All in 16ths of a pixel: from (x, y) by (bx, by), long of length; or round it from a to b, r away. */
struct line { int x, y, ax, ay, bx, by, r, length; };

static __attribute__((noinline)) int root(int x) { return (int)g_root((float)x); }

/* Good to a thousandth. A turn is 65536, and 16384 is 1. */
static int sine(int t)
{
	int h = t & 32767;
	h = h * (32768 - h) >> 14;
	h = h * (12698 + (h * 3686 >> 14)) >> 14;
	return t & 32768 ? -h : h;
}

/* how far to the right, or down, r in this direction is; 0 = up, and on clockwise */
static int right(int r, int t) { return r * sine(t) >> 14; }
static int down(int r, int t) { return right(r, t - 16384); }

static int distance(const struct line *l, int x, int y)
{
	x -= l->x;
	y -= l->y;
	int cross = x * l->by - y * l->bx, along = x * l->bx + y * l->by, d;
	if (l->r > 0) {
		if (cross >= 0 || y * l->ax >= x * l->ay)
			return __builtin_abs(root(x * x + y * y) - l->r);
		if (along < x * l->ax + y * l->ay) /* beyond the ends: the nearer one */
			return root((x - l->ax) * (x - l->ax) + (y - l->ay) * (y - l->ay));
	} else if (along > 0 && along < l->length * l->length) {
		d = __builtin_abs(cross) / l->length;
		return __builtin_abs(d + l->r);
	}
	if (along > 0) {
		x -= l->bx;
		y -= l->by;
	}
	d = root(x * x + y * y);
	return l->r > 0 ? d : __builtin_abs(d + l->r);
}

#define HALO 80

/* n lines as one shape in a box of pixels, `wide` from the middle to the edge. shine: with a light around it, and some of that on its
 * lower half. With NEON_DRAWN the program has its own */
#ifdef NEON_DRAWN
static void draw(const struct line *l, int n, int left, int top, int w, int h, int wide, uint16_t c, int shine);
#else
static __attribute__((noinline)) void mix(uint16_t *p, uint16_t c, int k) { *p = g_mix(*p, c, k); }

static void draw(const struct line *l, int n, int left, int top, int w, int h, int wide, uint16_t c, int shine)
{
	shine >>= paper;
	for (int y = top - 6; y < top + h + 6; y++) {
		uint16_t *p = g_line(y), body = shine ? g_mix(c, T->glow, (y - top + 6) * 12 / (h + 12)) : c;
		for (int x = left < 6 ? 0 : left - 6; p && x < left + w + 6 && x < LCD_W; x++) {
			int d = 999;
			for (int i = 0; i < n; i++) {
				int e = distance(&l[i], x * 16 + 8, y * 16 + 8);
				d = e < d ? e : d;
			}
			d -= wide;
			if (shine && d < HALO) {
				int e = HALO - (d < 0 ? 0 : d);
				mix(&p[x], T->accent, e * e * shine >> 11);
			}
			if (d < 8)
				mix(&p[x], body, d < -8 ? 16 : 8 - d);
		}
	}
}
#endif

/* x and y in 16ths of a pixel, u: one of its 32 parts in 256ths */
static void sign(int which, int x, int y, int u, int wide, uint16_t c, int shine)
{
	struct line l[9], *m = l;
	for (int i = first[which]; i < first[which + 1]; i++, m++) {
		const int8_t *f = pen[i];
		m->x = x + (u * f[0] >> 4);
		m->y = y + (u * f[1] >> 4);
		m->r = u * f[4] >> 4;
		m->bx = u * (f[2] - f[0]) >> 4;
		m->by = u * (f[3] - f[1]) >> 4;
		if (f[4] > 0) {
			m->ax = right(m->r, f[2] * 1024 + 16384);
			m->ay = down(m->r, f[2] * 1024 + 16384);
			m->bx = right(m->r, f[3] * 1024 + 16384);
			m->by = down(m->r, f[3] * 1024 + 16384);
		}
		m->length = root(m->bx * m->bx + m->by * m->by);
	}
	draw(l, m - l, x >> 4, y >> 4, u >> 3, which < SIGNS ? u >> 2 : u >> 3, wide, c, shine);
}

#if !defined(NEON_DRAWN) || defined(NEON_POINT)
/* "0:17" or "12 345", its middle at (x, y): as high as it can be, but not more than `high` nor wider than `wide` */
static void neon_figures(const char *s, int x, int y, int high, int wide, uint16_t c, int shine)
{
#define ADVANCE(c) ((c) == ':' || (c) == '.' ? 18 : (c) == ' ' ? 14 : 43) /* a figure's width, and what is between two */
	int all = -11, u = high * 4;
#ifdef SIM
	sim_note(s);
#endif
	for (const char *p = s; *p; p++)
		all += ADVANCE(*p);
	if (all * u > wide * 256)
		u = wide * 256 / all;
	for (x = x * 16 - (all * u >> 5); *s; x += ADVANCE(*s) * u >> 4, s++)
#ifdef NEON_POINT /* a sign of the program's own, a dot at the foot of its 32 by 32 */
		if (*s == '.')
			sign(NEON_POINT, x, y * 16, u, 9 + u / 10, c, shine);
		else
#endif
		if (*s != ' ')
			sign(*s == ':' ? COLON : *s - '0', x, y * 16 - 2 * u, u, 9 + u / 10, c, shine);
}
#endif

#endif
