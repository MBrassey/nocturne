/* A liquid in two dimensions, as it is to be seen while the player charges (chargeapp.c). How it works: docs/dev/liquid.md.
 *
 * Drops carry its movement. In each step they hand it to a grid; there gravity is added, and a pressure is found with which no cell gains or
 * loses anything; the drops take back what has changed (FLIP, on a staggered grid). Whole numbers only: a cell is ONE wide, and a speed of ONE
 * is a cell in a step. Whatever pulls, no number can get too large: speeds and sums have their limits, and no drop leaves the vessel.
 *
 * Who includes it says first how large the vessel is, NX times NY cells, and how many drops there can be, MOST. */
#ifndef A02_LIQUID_H
#define A02_LIQUID_H
#include <stdint.h>
#include <string.h>
#include "gfx.h"

#define BITS 11
#define ONE  (1 << BITS)
#define SIDE (NX + 2) /* with a cell more at each end, for what is taken from beyond the wall */
#define CELLS (SIDE * (NY + 2))
#define EDGE (ONE / 5) /* no drop comes nearer to a wall */
#define A_DROP 256     /* what one drop gives to the cells around it.. */
#ifndef FULL
#define FULL 800       /* ..and what a cell has of it at rest */
#endif
#define HALF (FULL / 2) /* here is the surface */
#ifndef TURNS
#define TURNS 10       /* of looking for the pressure: few are enough, as it begins with that of the step before */
#endif
#ifndef BOLD
#define BOLD 461       /* of 256: each turn goes so far beyond what it has found, as all the pressure from top to bottom has to be found in a few */
#endif
#ifndef KEEP
#define KEEP 248       /* of 256: what a drop keeps of its own movement; the rest is that of its neighbors.. */
#endif
#ifndef STAY
#define STAY 254       /* ..and of all its movement in each step. The rest goes: so the liquid comes to rest */
#endif

#define INLINE static inline __attribute__((always_inline))

/* ---- two numbers of 16 bits in a word ---- */
#ifdef __arm__
#include <arm_acle.h>
INLINE uint32_t more2(uint32_t a, uint32_t b) { return __uqadd16(a, b); } /* not beyond 65,535 */
INLINE int32_t low_low(uint32_t a, uint32_t b, int32_t sum) { return __smlabb((int32_t)a, (int32_t)b, sum); }
INLINE int32_t low_high(uint32_t a, uint32_t b, int32_t sum) { return __smlabt((int32_t)a, (int32_t)b, sum); }
INLINE int32_t high_low(uint32_t a, uint32_t b, int32_t sum) { return __smlatb((int32_t)a, (int32_t)b, sum); }
INLINE int32_t high_high(uint32_t a, uint32_t b, int32_t sum) { return __smlatt((int32_t)a, (int32_t)b, sum); }
INLINE int32_t by_high(int32_t a, uint32_t b, int32_t sum) { return __smlawt(a, (int32_t)b, sum); } /* a times that, by 65536 */
INLINE int fast(int v) { return __ssat(v, 14); } /* four cells in a step are the most */
INLINE int within16(int v) { return __ssat(v, 16); }
INLINE int within23(int v) { return __ssat(v, 23); }
#else
INLINE uint32_t more2(uint32_t a, uint32_t b)
{
	uint32_t l = (a & 0xffff) + (b & 0xffff), h = (a >> 16) + (b >> 16);
	return (l > 0xffff ? 0xffff : l) | (h > 0xffff ? 0xffff : h) << 16;
}
INLINE int32_t low_low(uint32_t a, uint32_t b, int32_t sum) { return sum + (int16_t)a * (int16_t)b; }
INLINE int32_t low_high(uint32_t a, uint32_t b, int32_t sum) { return sum + (int16_t)a * (int16_t)(b >> 16); }
INLINE int32_t high_low(uint32_t a, uint32_t b, int32_t sum) { return sum + (int16_t)(a >> 16) * (int16_t)b; }
INLINE int32_t high_high(uint32_t a, uint32_t b, int32_t sum) { return sum + (int16_t)(a >> 16) * (int16_t)(b >> 16); }
INLINE int32_t by_high(int32_t a, uint32_t b, int32_t sum) { return sum + (int32_t)((int64_t)a * (int16_t)(b >> 16) >> 16); }
INLINE int fast(int v) { return v > 8191 ? 8191 : v < -8192 ? -8192 : v; }
INLINE int within16(int v) { return v > 32767 ? 32767 : v < -32768 ? -32768 : v; }
INLINE int within23(int v) { return v > 4194303 ? 4194303 : v < -4194304 ? -4194304 : v; }
#endif
typedef uint32_t __attribute__((may_alias)) word;
typedef uint32_t __attribute__((aligned(2), may_alias)) pair; /* two neighbors in a row of numbers of 16 bits */

/* ---- what stays ---- */
struct drop { uint16_t x, y; int16_t u, v; };
static struct drop drop[MOST];
static int drops;
static int16_t kept[CELLS]; /* the pressure of the last step: the next one begins with it. 1 = one of speed */

/* ---- what is only there during a step: in the drawing buffer, and on the stack ---- */
/* How much the drops gave to the left and to the upper side of.. to each cell */
struct work { uint16_t wu[CELLS], wv[CELLS], mass[CELLS]; } __attribute__((may_alias));
#define WORK ((struct work *)(void *)strip)
_Static_assert(sizeof(struct work) <= sizeof(strip), "drawing buffer");
/* While the pressure is looked for, over wu and wv: what the cell gains; how much of the pressure around counts, 0 = dry */
struct cell { int16_t want; uint16_t part; } __attribute__((may_alias));
#define CELL ((struct cell *)(void *)strip)
union flow { int32_t sum; uint32_t both; struct { int16_t now, was; } is; }; /* first a sum, then the speed after this step, and the one before */
struct grid { union flow u[CELLS], v[CELLS]; }; /* between a cell and the one to its right, and the one below it */

/* Where something lies between four numbers of the grid, and how much each of them counts, 256 in all: the upper two, the lower two */
struct spot { int n; uint32_t top, low; };
INLINE struct spot spot(uint32_t x, uint32_t y)
{
	uint32_t a = (x >> (BITS - 4) & 15) * 65535 + 16, b = y >> (BITS - 4) & 15;
	return (struct spot){ (int)((y >> BITS) * SIDE + (x >> BITS)), a * (16 - b), a * b };
}
#define NEAREST (ONE / 32)
#define TO_MIDDLE (ONE / 2 + NEAREST)

INLINE void give(union flow *f, uint16_t *w, struct spot s, uint32_t speed)
{
	f += s.n;
	f[0].sum = low_low(s.top, speed, f[0].sum);
	f[1].sum = high_low(s.top, speed, f[1].sum);
	f[SIDE].sum = low_low(s.low, speed, f[SIDE].sum);
	f[SIDE + 1].sum = high_low(s.low, speed, f[SIDE + 1].sum);
	pair *a = (pair *)(w + s.n), *b = (pair *)(w + s.n + SIDE);
	*a = more2(*a, s.top);
	*b = more2(*b, s.low);
}

INLINE void more(uint16_t *a, uint16_t b) { *a = (uint16_t)more2(*a, b); }

static void to_grid(struct grid *g)
{
	struct work *w = WORK;
	memset(g, 0, sizeof(*g));
	memset(w, 0, sizeof(*w));
	for (const struct drop *d = drop, *end = d + drops; d < end; d++) {
		uint32_t x = d->x + NEAREST, y = d->y + NEAREST, mx = x + ONE / 2, my = y + ONE / 2;
		give(g->u, w->wu, spot(x, my), (uint32_t)(d->u >> 1)); /* half of it: so the sum has room, even if all of them were in one place */
		give(g->v, w->wv, spot(mx, y), (uint32_t)(d->v >> 1));
		struct spot s = spot(mx, my);
		pair *a = (pair *)(w->mass + s.n), *b = (pair *)(w->mass + s.n + SIDE);
		*a = more2(*a, s.top);
		*b = more2(*b, s.low);
	}
	/* what went beyond a wall belongs to the cell before it */
	for (int i = 0; i < SIDE; i++) {
		int low = NY * SIDE + i, over = low + SIDE;
		g->u[SIDE + i].sum += g->u[i].sum; more(&w->wu[SIDE + i], w->wu[i]);
		g->u[low].sum += g->u[over].sum; more(&w->wu[low], w->wu[over]);
		more(&w->mass[SIDE + i], w->mass[i]); more(&w->mass[low], w->mass[over]);
	}
	for (int l = 0, r = NX; l < CELLS; l += SIDE, r += SIDE) {
		g->v[l + 1].sum += g->v[l].sum; more(&w->wv[l + 1], w->wv[l]);
		g->v[r].sum += g->v[r + 1].sum; more(&w->wv[r], w->wv[r + 1]);
		more(&w->mass[l + 1], w->mass[l]); more(&w->mass[r], w->mass[r + 1]);
	}
}

INLINE void speed(union flow *f, int w, int pull)
{
	w >>= 1; /* to_grid() */
	if (!w) {
		f->sum = 0;
		return;
	}
	int v = (f->sum + (f->sum < 0 ? -w : w) / 2) / w;
	f->is.now = (int16_t)fast(v + pull);
	f->is.was = (int16_t)v;
}

/* The surface lies between the middle of a wet cell and that of a dry one beside it: there the mass is half of what it is inside. How far that
 * is from the wet one, 256 = all the way: the pressure is none there, and not only in the middle of the dry one. So waves that are lower than a
 * cell feel it, too, and the surface gets even. */
static __attribute__((noinline)) int reach(int in, int out)
{
	int all = in - out, to = all > 0 ? (in - HALF) * 256 / all : 256;
	return to < 48 ? 48 : to > 256 ? 256 : to;
}

/* Beyond the walls lies more than any cell can hold: so it counts as wet, and is no side through which anything flows */
#define WALL 0xffff

/* What a wet cell gains in this step; and how many sides it has, 256 for each: more for one to the dry, the nearer the surface is */
static int gains(const struct grid *g, const uint16_t *mass, int n, int *sides)
{
	int m = mass[n], over = m - FULL, all = 0, inside = 1;
	const int beside[4] = { mass[n - 1], mass[n + 1], mass[n - SIDE], mass[n + SIDE] };
	for (int k = 0; k < 4; k++) {
		int o = beside[k];
		if (o == WALL)
			continue;
		inside &= o >= HALF;
		all += o >= HALF ? 256 : 65536 / reach(m, o);
	}
	*sides = all;
	/* one that has too much is to lose some; inside, one that has too little is to gain */
	over = over > 2 * FULL ? 2 * FULL : over < -FULL / 2 ? -FULL / 2 : over;
	return g->u[n - 1].is.now - g->u[n].is.now + g->v[n - SIDE].is.now - g->v[n].is.now + (inside ? over / 2 : over > FULL / 16 ? (over - FULL / 16) / 2 : 0);
}

/* The pressure on both sides of one that is wet or has a wet one beside it changes the speed between them */
INLINE void press_on(union flow *at, int f) { at->is.now = (int16_t)fast(at->is.now - ((f + 8) >> 4)); }

/* Nothing goes through a wall */
INLINE void wall_in(struct grid *g, uint16_t *mass)
{
	for (int l = 0; l < CELLS; l += SIDE) {
		mass[l] = mass[l + NX + 1] = WALL;
		g->u[l].is.now = g->u[l + NX].is.now = 0;
	}
	for (int i = 0; i < SIDE; i++) {
		mass[i] = mass[(NY + 1) * SIDE + i] = WALL;
		g->v[i].is.now = g->v[NY * SIDE + i].is.now = 0;
	}
}

/* Beyond the walls it is as fast as before them */
INLINE void beyond(struct grid *g)
{
	for (int i = 0; i < SIDE; i++)
		g->u[i] = g->u[SIDE + i], g->u[(NY + 1) * SIDE + i] = g->u[NY * SIDE + i];
	for (int l = 0; l < CELLS; l += SIDE)
		g->v[l] = g->v[l + 1], g->v[l + NX + 1] = g->v[l + NX];
}

struct row { uint16_t from, to; }; /* the wet ones of each row lie between these */

/* What each wet one wants to gain, and how much of that each turn gives it */
INLINE void wishes(const struct grid *g, const uint16_t *mass, struct cell *cell, int32_t *p, struct row *row)
{
	for (int j = 1; j <= NY; j++) {
		int first = 0, last = -1;
		for (int n = j * SIDE + 1; n <= j * SIDE + NX; n++) {
			if (mass[n] < HALF) {
				p[n] = 0;
				cell[n].part = 0;
				continue;
			}
			first = first ? first : n;
			last = n;
			int sides, want = gains(g, mass, n, &sides);
			cell[n].want = (int16_t)within16(want);
			cell[n].part = (uint16_t)(sides == 1024 ? BOLD * 16 : BOLD * 64 * 256 / sides); /* 16384 = 1 */
		}
		row[j].from = (uint16_t)(first ? first : 1);
		row[j].to = (uint16_t)(last + 1);
	}
}

/* One turn: each wet one looks at the four beside it, and takes the pressure with which it would gain what it wants */
INLINE void settle(const struct cell *cell, int32_t *p, const struct row *row)
{
	for (int j = 1; j <= NY; j++) {
		int32_t *at = p + row[j].from, *end = p + row[j].to, left = at[-1], here = at[0];
		for (const word *c = (const word *)(cell + row[j].from); at < end; at++) {
			uint32_t is = *c++;
			int32_t next = at[1];
			if (__builtin_expect(is >> 16, 1)) {
				int32_t all = low_low(is, 16, left + next + at[-SIDE] + at[SIDE]);
				/* more than all of the new one, less what that is more of the old one */
				*at = here = within23(by_high(all * 4, is, here * (256 - BOLD) >> 8));
			}
			left = here;
			here = next;
		}
	}
}

/* This one and those to the right of it and below it; and to the left and above, if they are dry */
INLINE void press(struct grid *g, const uint16_t *mass, const int32_t *p, const struct row *row)
{
	for (int j = 1; j <= NY; j++)
		for (int n = row[j].from; n < row[j].to; n++) {
			int m = mass[n], o;
			if (m < HALF)
				continue;
			if ((o = mass[n + 1]) != WALL)
				press_on(&g->u[n], o >= HALF ? p[n + 1] - p[n] : -p[n] * 256 / reach(m, o));
			if ((o = mass[n + SIDE]) != WALL)
				press_on(&g->v[n], o >= HALF ? p[n + SIDE] - p[n] : -p[n] * 256 / reach(m, o));
			if ((o = mass[n - 1]) < HALF)
				press_on(&g->u[n - 1], p[n] * 256 / reach(m, o));
			if ((o = mass[n - SIDE]) < HALF)
				press_on(&g->v[n - SIDE], p[n] * 256 / reach(m, o));
		}
}

static void solve(struct grid *g, int right, int down)
{
	struct work *w = WORK;
	uint16_t *mass = w->mass;
	int32_t p[CELLS]; /* the pressure, 16 = one of speed */
	struct row row[NY + 2];
	for (int n = 0; n < CELLS; n++) {
		speed(&g->u[n], w->wu[n], right);
		speed(&g->v[n], w->wv[n], down);
		if (mass[n] == WALL) /* hundreds of drops in one cell are still none */
			mass[n]--;
	}
	wall_in(g, mass);
	for (int n = CELLS; n--;)
		p[n] = kept[n] * 16;
	wishes(g, mass, CELL, p, row);
	for (int turn = 0; turn < TURNS; turn++)
		settle(CELL, p, row);
	press(g, mass, p, row);
	for (int n = 0; n < CELLS; n++)
		kept[n] = (int16_t)within16((p[n] + 8) >> 4);
	beyond(g);
}

/* The speed there after this step; and what a drop's own becomes */
INLINE int take(const union flow *f, struct spot s, int16_t *own)
{
	f += s.n;
	uint32_t a = f[0].both, b = f[1].both, c = f[SIDE].both, d = f[SIDE + 1].both;
	int now = high_low(s.low, d, low_low(s.low, c, high_low(s.top, b, low_low(s.top, a, 128)))) >> 8;
	int was = high_high(s.low, d, low_high(s.low, c, high_high(s.top, b, low_high(s.top, a, 128)))) >> 8;
	int v = now * STAY + (*own - was) * (KEEP * STAY / 256);
	*own = (int16_t)fast((v + (int)((uint32_t)(v >> 31) >> 24)) >> 8); /* towards none, so that it ends */
	return now;
}

static void from_grid(const struct grid *g)
{
	for (struct drop *d = drop, *end = d + drops; d < end; d++) {
		uint32_t x = d->x + NEAREST, y = d->y + NEAREST;
		int nx = d->x + take(g->u, spot(x, y + ONE / 2), &d->u), ny = d->y + take(g->v, spot(x + ONE / 2, y), &d->v);
		if (nx < EDGE)
			nx = EDGE, d->u = (int16_t)(d->u < 0 ? -d->u / 4 : d->u);
		else if (nx > NX * ONE - EDGE)
			nx = NX * ONE - EDGE, d->u = (int16_t)(d->u > 0 ? -d->u / 4 : d->u);
		if (ny < EDGE)
			ny = EDGE, d->v = (int16_t)(d->v < 0 ? -d->v / 4 : d->v);
		else if (ny > NY * ONE - EDGE)
			ny = NY * ONE - EDGE, d->v = (int16_t)(d->v > 0 ? -d->v / 4 : d->v);
		d->x = (uint16_t)nx;
		d->y = (uint16_t)ny;
	}
}

/* The pull is what is added to the speed in this step. `g` is what it has found out: how fast the liquid is, and where. Needs 12 bytes of the stack
 * for each cell, with that, and the drawing buffer */
static __attribute__((noinline)) void step(struct grid *g, int right, int down)
{
	to_grid(g);
	solve(g, fast(right), fast(down));
	from_grid(g);
}
#ifdef SIM
/* After each step: whatever the player is made to feel, every drop is between the edges, and there are as many as there have to be. there < 0: any number */
static void sim_drops(int there)
{
	void sim_must(int ok, const char *what);
	for (int i = 0; i < drops; i++)
		sim_must(drop[i].x >= EDGE && drop[i].x <= NX * ONE - EDGE && drop[i].y >= EDGE && drop[i].y <= NY * ONE - EDGE, "a drop of the liquid is outside");
	static int was, steps; /* since it has to be another amount. From the least to the most it takes 204 of them (liquidapp.c: pour()) */
	steps = there == was && there >= 0 ? steps + 1 : 0;
	was = there;
	sim_must(drops <= MOST && (steps < 240 || drops == there), "there is more or less of the liquid than there has to be");
}
#else
#define sim_drops(there)
#endif

#endif
