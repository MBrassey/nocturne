/* The Clock's figures, as if written with a pen of light: for the Clock, and for an alarm on the page of Copy files (usbalarm.c). Whoever includes this
 * sets `paper` once the theme is known. */
#ifndef A02_FIGURES_H
#define A02_FIGURES_H
#include <string.h>
#include "alarm.h"
#include "settings.h"
#include "ui.h"

#define SMALL __attribute__((noinline)) /* used often: once is shorter */

static int paper; /* dark on light: a theme like a printed page */

/* Figures and signs are drawn with a pen: { x, y, x, y, 0 } is a line, { x, y, from, to, radius } a part of a circle, at least
 * half of it, clockwise and in 64ths of a turn from the right on, and with a radius below 0 both ends of the line are such halves.
 * A figure is 32 wide and 64 high, a sign 32 by 32. */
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
	{ 2, 63, 2, 63, 0 },                      /* . */
#ifndef NO_SIGNS /* of the Clock's pages */
	{ 16, 16, 0, 0, 15 }, { 16, 16, 16, 7, 0 }, { 16, 16, 22, 20, 0 },
	{ 16, 12, 32, 0, 10 }, { 6, 12, 3, 24, 0 }, { 26, 12, 29, 24, 0 }, { 3, 24, 29, 24, 0 }, { 14, 30, 18, 30, 0 },
	{ 16, 19, 0, 0, 12 }, { 16, 1, 16, 6, 0 }, { 12, 1, 20, 1, 0 }, { 16, 19, 21, 13, 0 },
	{ 6, 1, 26, 1, 0 }, { 6, 31, 26, 31, 0 }, { 8, 1, 24, 31, 0 }, { 24, 1, 8, 31, 0 },
	{ 3, 5, 29, 5, 0 }, { 29, 5, 29, 29, 0 }, { 29, 29, 3, 29, 0 }, { 3, 29, 3, 5, 0 }, { 3, 13, 29, 13, 0 },
	{ 10, 1, 10, 5, 0 }, { 22, 1, 22, 5, 0 },
#endif
};
static const uint8_t first[] = { 0, 1, 3, 6, 8, 11, 14, 16, 18, 20, 22, 24, 25, 28, 33, 37, 41, 48 };
enum { COLON = 10, POINT, SIGNS };

/* All in 16ths of a pixel: from (x, y) by (bx, by), long of length; or round it from a to b, r away. */
struct line { int x, y, ax, ay, bx, by, r, length; };

static SMALL int root(int x) { return (int)g_root((float)x); }
static SMALL void mix(uint16_t *p, uint16_t c, int k) { *p = g_mix(*p, c, k); }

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

/* n lines as one shape, `wide` from the middle to the edge, between two rows. shine: with a light around it, and some of that on its lower half. How far it
 * is from a pixel tells also how many of the next ones are too far away: they are passed over */
static void draw(const struct line *l, int n, int top, int h, int wide, uint16_t c, int shine)
{
	shine >>= paper; /* there it is a shadow */
	int reach = shine ? HALO + 2 - root(2048 / shine) : 8; /* what is farther away gets less than a 16th */
	for (int y = top - 6; y < top + h + 6; y++) {
		uint16_t *p = g_line(y);
		if (!p)
			continue;
		uint16_t body = shine ? g_mix(c, T->glow, (y - top + 6) * 12 / (h + 12)) : c;
		for (int x = g_x0, met = 0; x < g_x1; x++) {
			int d = 999;
			for (int i = 0; i < n; i++) {
				int e = distance(&l[i], x * 16 + 8, y * 16 + 8);
				d = e < d ? e : d;
			}
			d -= wide;
			if (d > reach) {
				x += met ? LCD_W : (d - reach) >> 4;
				continue;
			}
			met = n == 1 && !l->r; /* a single straight line does not come again */
			if (shine && d > -8) {
				int e = HALO - (d < 0 ? 0 : d);
				mix(&p[x], T->accent, e * e * shine >> 11);
			}
			if (d < 8)
				mix(&p[x], body, d < -8 ? 16 : 8 - d);
		}
	}
}

/* x and y in 16ths of a pixel, u: one of its 32 parts in 256ths */
static void sign(int which, int x, int y, int u, int wide, uint16_t c, int shine)
{
	struct line l[8], *m = l;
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
	draw(l, m - l, y >> 4, which < SIGNS ? u >> 2 : u >> 3, wide, c, shine);
}

/* ---------- figures ---------- */

#ifdef NO_POINT /* stands among them */
#define IS_POINT(c) 0
#else
#define IS_POINT(c) ((c) == '.')
#endif
#define ADVANCE(c) ((c) == ':' || IS_POINT(c) ? 18 : 43)
#ifndef NO_ROWS /* of figures */
enum { NONE_LIT = 9, IN_LIGHT };
static int lit;   /* the middle of the figures that can be changed */
static uint16_t weak(int hot) { return hot == IN_LIGHT ? ON_GLASS : T->dim; }

/* "19:05", its upper edge at y; what follows a point is half as high. hot: only this one of the parts between the colons is lit, or
 * with 0 all are, or they lie IN_LIGHT. x in 16ths of a pixel, and so is what it returns: where the next figure would begin */
static int figures(const char *s, int x, int y, int u, int hot)
{
	int from = x;
	for (int part = 1; *s; x += u * ADVANCE(*s) >> 4, s++) {
		int on = !hot || (part == hot && *s != ':');
		if (IS_POINT(*s)) {
			y += u >> 3;
			u /= 2;
		}
		sign(*s == ':' ? COLON : IS_POINT(*s) ? POINT : *s - '0', x, y * 16, u, 9 + u / 10, on ? T->text : weak(hot), on ? 5 : 0);
		if (*s == ':') {
			part++;
			from = x + (u * ADVANCE(':') >> 4);
		} else if (on) {
			lit = (from + x + 2 * u) >> 5;
		}
	}
	return x;
}

/* in the middle of w pixels, or smaller if it is too wide for them; its middle at y */
static int figures_in(const char *s, int w, int y, int u, int hot)
{
	int all = -22;
	for (const char *p = s, *half = IS_POINT('.') ? strchr(s, '.') : 0; *p; p++)
		all += half && p >= half ? ADVANCE(*p) : 2 * ADVANCE(*p);
	if (all * u > (w - 7) * 512) /* some room for its light */
		u = (w - 7) * 512 / all;
	all += *s == '1' ? 18 : 0; /* its left part is empty. Only at the front: else all of them would move with every minute */
	return figures(s, (w + 6) * 8 - (all * u >> 6), y - (u >> 3), u, hot);
}
#endif

#ifndef NO_TIME
static void time_big(int at, int y, int high, int hot)
{
	char s[8];
	const char *half = clock_half(at);
	clock_str(s, at);
	int x = figures_in(s, *half ? 102 : 122, y, high * 4, hot) >> 4;
	g_text(&f_body, x - 1, y + high / 2 - 16, half, weak(hot));
}
#endif

#endif
