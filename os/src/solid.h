/* Solids made of lines of light that turn in depth: what is near is bright, what is far is faint, and the corners are points of light. For a program
 * (app.h) that includes it: the functions are its own. If it has neon.h or figures.h as well, those come first.
 *
 *   solid(TESSERACT, 64 * 16, 47 * 16, 24 * 16, spin, tilt, 0, 16);
 *
 * in its scene, and that is all: whole numbers, nothing to prepare or to keep. solid_orbit() draws a ring round it on which a star runs. docs/dev/design.md
 * says how it looks and what it takes.
 *
 * A part of the system that draws with solid_line() alone says where that lies, SOLID_AT, and where it has the ramp of its light: solid_ramp. */
#ifndef A02_SOLID_H
#define A02_SOLID_H
#include <string.h>
#include "ui.h"
#ifndef SOLID_AT
#define SOLID_AT
#endif

/* As many as the week has days. RHOMBIC: the dodecahedron of twelve rhombs, as a garnet has it. The last one is a cube of four dimensions: it turns through
 * itself, so that the inner cube becomes the outer one. */
enum { TETRAHEDRON, OCTAHEDRON, CUBE, CUBOCTAHEDRON, RHOMBIC, DODECAHEDRON, TESSERACT, SOLIDS };

/* Two triangles in each other, one of them upside down, are a star with six points, and to many people that says something. So there is no solid here that
 * could look like one: no icosahedron, whose faces do so in front of each other, and these two lean no farther towards whoever looks. gfx_test.c tries it. */
#define SOLID_LEANS 3000 /* 16 degrees */
#define SOLID_FACES(shape) ((shape) == OCTAHEDRON || (shape) == CUBOCTAHEDRON)
#ifdef SIM
void sim_must(int ok, const char *what);
#endif

#if !defined(A02_NEON_H) && !defined(A02_FIGURES_H)
/* Good to a thousandth. A turn is 65536, and 16384 is 1. */
SOLID_AT static int sine(int t)
{
	int h = t & 32767;
	h = h * (32768 - h) >> 14;
	h = h * (12698 + (h * 3686 >> 14)) >> 14;
	return t & 32768 ? -h : h;
}
#endif

/* Their corners, up to 125 from the middle, in up to five rings about the upright axis: how high a ring is, how far from the axis (below 0: half a step on),
 * and how many it has. There is an edge wherever two corners are as far from each other as the last number says: the square of it in 512ths. */
static const int8_t solids[][16] = {
	{ 125, 0, 1, -42, 118, 3, [15] = 81 }, { 125, 0, 1, 0, 125, 4, -125, 0, 1, [15] = 61 }, { 125, 0, 1, 42, -118, 3, -42, 118, 3, -125, 0, 1, [15] = 41 },
	{ 88, 88, 4, 0, -125, 4, -88, 88, 4, [15] = 31 }, { 125, 0, 1, 62, -88, 4, 0, 125, 4, -62, -88, 4, -125, 0, 1, 23 },
	{ 99, 76, 5, 23, 123, 5, -23, -123, 5, -99, -76, 5, [15] = 16 }, { 72, 102, 4, -72, 102, 4, 72, 102, 4, -72, 102, 4, [15] = 41 } };
#define CORNERS 20 /* the most */

/* light from none by the accent of the theme to the white of its words; red, green and blue apart, for adding */
#ifndef solid_ramp
static uint32_t solid_ramp[33];
#endif

/* So much light falls on a pixel, up to 32. A page that is light itself takes ink: then the first number of the ramp is 1. */
static inline void solid_add(uint16_t *p, int k)
{
	k = k > 32 ? 32 : k;
	if (solid_ramp[0]) {
		*p = g_mix(*p, T->accent, k / 2);
		return;
	}
	uint32_t v = ((*p | (uint32_t)*p << 16) & 0x07e0f81f) + solid_ramp[k], over = v & 0x08010020;
	v = (v | (over - (over >> 5))) & 0x07e0f81f; /* what ran over is full */
	*p = (uint16_t)(v | v >> 16);
}

/* Who wants to bend or dim it, as below the surface of a liquid, defines SOLID_DOT(x, y, k) before the file is included, and calls solid_dot(). p is the
 * pixel. */
#ifdef SOLID_DOT
static __attribute__((unused)) void solid_dot(int x, int y, int k)
{
	uint16_t *row = g_line(y);
	if (row && x >= g_x0 && x < g_x1)
		solid_add(&row[x], k);
}
#endif

/* How bright a line is, up to 32, so many 16ths of a pixel from its middle. As a table it takes half the time */
#ifdef SOLID_KEPT
static const uint8_t solid_light[] = { 33, 31, 29, 28, 26, 25, 22, 21, 19, 18, 16, 14, 12, 11, 9, 8, 6, 4, 2, 2, 2, 2, 2, 2, 2, 1, 1, 1, 1, 1, 1, 1, 1, 1, [40] = 0 };
#define SOLID_LIGHT(d) solid_light[d]
#else
#define SOLID_LIGHT(d) (((56 - (d)) * (56 - (d)) >> 9) + ((d) < 18 ? 27 - ((d) * 3 >> 1) : 0))
#endif

/* A line. Its ends: x and y in 16ths of a pixel, and how much light, 256 for the nearest */
SOLID_AT static __attribute__((noinline)) void solid_line(const int *a, const int *b)
{
	int w = __builtin_abs(b[0] - a[0]), h = __builtin_abs(b[1] - a[1]), up = h > w, over = !up; /* it is followed along its longer side, `up`.. */
	if (a[up] > b[up]) {
		const int *c = a;
		a = b;
		b = c;
	}
	int n = b[up] - a[up] + 1, thin = n * 256 / ((int)g_root((float)(w * w + h * h)) + 1); /* ..and a pixel beside it is nearer than straight across */
	int box[2][2] = { { g_x0, g_x1 }, { g_y0, g_y1 } }, way = up ? 1 : LCD_W;
	uint16_t *first = g_line(g_y0) - g_y0 * LCD_W; /* the pixel at 0, 0 */
	int i = (a[up] + 7) >> 4;
	for (i = i < box[up][0] ? box[up][0] : i; i < box[up][1] && i * 16 + 8 <= b[up]; i++) {
		int at = i * 16 + 8 - a[up], mid = a[over] + (b[over] - a[over]) * at / n, light = a[2] + (b[2] - a[2]) * at / n;
		int j = (mid - 32) >> 4, end = j + 5;
		j = j < box[over][0] ? box[over][0] : j;
		end = end > box[over][1] ? box[over][1] : end;
		for (uint16_t *p = first + i * (LCD_W + 1 - way) + j * way; j < end; j++, p += way) {
			int d = __builtin_abs(j * 16 + 8 - mid) * thin >> 8, k = SOLID_LIGHT(d) * light >> 8;
#ifdef SOLID_DOT
			(void)p;
			if (k > 0)
				SOLID_DOT(up ? j : i, up ? i : j, k);
#else
			if (k) /* every other one gets none */
				solid_add(p, k);
#endif
		}
	}
}

/* A picture is made in strips (gfx.h), and its lines are the same in all of them. Who draws many pictures and has the room says how many lines there can be,
 * SOLID_KEPT: then all that is below only notes them, once for a picture after solid_n = 0, and solid_lines() draws those that cross this strip */
#ifdef SOLID_KEPT
static struct { int a[3], b[3]; } solid_kept[SOLID_KEPT] FAR;
static int solid_n;
static __attribute__((noinline)) void solid_keep(const int *a, const int *b)
{
	memcpy(solid_kept[solid_n].a, a, sizeof(solid_kept[0].a));
	memcpy(solid_kept[solid_n++].b, b, sizeof(solid_kept[0].b));
}

static void solid_lines(void)
{
	for (int i = 0; i < solid_n; i++) {
		const int *a = solid_kept[i].a, *b = solid_kept[i].b;
		int top = a[1] < b[1] ? a[1] : b[1], end = a[1] + b[1] - top;
		if (top - 40 < g_y1 * 16 && end + 40 > g_y0 * 16)
			solid_line(a, b);
	}
}
#define SOLID_LINE solid_keep
#else
#define SOLID_LINE solid_line
#endif

SOLID_AT static __attribute__((noinline)) void solid_turn(int *a, int *b, int angle)
{
	int s = sine(angle), c = sine(angle + 16384), x = *a;
	*a = (x * c - *b * s) >> 14;
	*b = (x * s + *b * c) >> 14;
}

/* From where one looks: its middle at x, y, its corners r away from there, all in 16ths of a pixel. tilt: the upright axis leans towards whoever looks,
 * roll: and to the side; a turn is 65536. light: 16 = as bright as it can be */
struct view { int x, y, r, tilt, roll, light; };

/* u: a point, to the right, down and nearer, 8000 = r. seen: as solid_line() wants it. Whoever looks is four times as far away as it is large */
SOLID_AT static __attribute__((noinline)) void solid_seen(int *u, const struct view *v, int *seen)
{
	solid_turn(&u[2], &u[1], v->tilt);
	solid_turn(&u[0], &u[1], v->roll);
	int far = 32000 - u[2], near = 16000 + u[2];
	seen[0] = v->x + u[0] * 4 * v->r / far;
	seen[1] = v->y + u[1] * 4 * v->r / far;
	seen[2] = near * near / 2250000 * v->light >> 4;
}

struct corner { int at[4], seen[3]; }; /* where it is, before anybody looks, and then */

static inline int solid_corners(struct corner *c, int shape, int spin, const struct view *view)
{
	int n = 0;
	for (const int8_t *ring = solids[shape]; ring < solids[shape] + 15; ring += 3) {
		for (int j = 0; j < ring[2]; j++, c++, n++) {
			int turn = spin + (2 * j + (ring[1] < 0)) * 32768 / ring[2], from = __builtin_abs(ring[1]), *v = c->at, u[3];
			v[0] = from * sine(turn) >> 8;
			v[1] = -64 * ring[0];
			v[2] = from * sine(turn + 16384) >> 8;
			v[3] = 4736; /* the fourth dimension: from here it looks as large as it is */
			if (shape == TESSERACT) {
				v[3] = n < 8 ? 4608 : -4608;
				solid_turn(&v[1], &v[3], spin);
			}
			for (int k = 0; k < 3; k++)
				u[k] = v[k] * 9088 / (13824 - v[3]);
			solid_seen(u, view, c->seen);
		}
	}
	return n;
}

static inline int solid_edge(int shape, const struct corner *a, const struct corner *b)
{
	int d = -512 * solids[shape][15];
	for (int j = 0; j < 4; j++) {
		int e = (a->at[j] - b->at[j]) >> 6;
		d += e * e;
	}
	return d > -1500 && d < 1500;
}

/* A point of light: two short lines that cross */
static inline void solid_point(const int *at, int r)
{
	int p[3] = { at[0] - r, at[1], at[2] }, q[3] = { at[0] + r, at[1], at[2] };
	SOLID_LINE(p, q);
	p[0] += r, q[0] -= r, p[1] -= r, q[1] += r;
	SOLID_LINE(p, q);
}

static inline void solid_ramps(void)
{
	for (int i = 1; i <= 32; i++) {
		uint32_t v = i < 16 ? g_mix(0, T->accent, i) : g_mix(T->accent, T->text, i - 16);
		solid_ramp[i] = (v | v << 16) & 0x07e0f81f;
	}
	solid_ramp[0] = on_paper();
}

/* spin: how far it has turned about the upright axis */
static __attribute__((unused)) void solid_in(int shape, int spin, const struct view *view)
{
#ifdef SIM
	sim_must(!SOLID_FACES(shape) || ((view->tilt + SOLID_LEANS) & 65535) <= 2 * SOLID_LEANS, "a solid leans so far that it could look like a star");
#endif
	struct corner all[CORNERS], *end = all + solid_corners(all, shape, spin, view);
	solid_ramps();
	for (struct corner *a = all; a < end; a++) {
		solid_point(a->seen, 20);
		for (struct corner *b = all; b < a; b++)
			if (solid_edge(shape, a, b))
				SOLID_LINE(a->seen, b->seen);
	}
}

static inline void solid(int shape, int x, int y, int r, int spin, int tilt, int roll, int light)
{
	struct view view = { x, y, r, tilt, roll, light };
	solid_in(shape, spin, &view);
}

/* What runs clockwise about the upright axis: `at` is how far it has come from the farthest point, and star, three numbers, where it is seen then */
SOLID_AT static __attribute__((unused)) void solid_runs(const struct view *view, int at, int *star)
{
	int u[3] = { sine(at) >> 1, 0, -sine(at + 16384) >> 1 };
	solid_seen(u, view, star);
}

/* ..and its way, a ring behind solid(): behind what runs on it the ring is bright for a quarter of a turn, the rest of it is faint */
SOLID_AT static __attribute__((unused)) void solid_orbit(const struct view *view, int at, int *star)
{
	struct { int at[3]; } last;
	for (int i = 64; i >= 0; i--) {
		int tail = i < 16 ? 16 - i : 0;
		solid_runs(view, at - i * 1024, star);
		star[2] = (star[2] * 5 + tail * tail * 11) >> 4;
		if (i < 64)
			SOLID_LINE(last.at, star);
		memcpy(&last, star, sizeof(last));
	}
}

#endif
