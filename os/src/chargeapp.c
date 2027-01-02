/* While the player charges and nobody needs it: a luminous liquid shoots in where the cable is, splashes against the other side, and fills the display as
 * far as the battery is full. As long as it charges, a little goes on flowing in. It lies as the player is held, and splashes when that is shaken. A solid
 * made of lines of light floats in it. When the battery is full, the page is a clock. Any button leads back to where one was; music and the end of
 * charging do, too. It opens by itself: charges() in shell/cable.c. See app.h; how it works, and what it costs: docs/dev/liquid.md.
 *
 * Every 32 ms it makes two steps of the liquid, and then one picture. In between it looks after the watchdog and USB (wdt_feed()): so nobody waits for
 * longer than one of these pieces, and each takes less than 5 ms. */
#include <string.h>
#include "alarm.h"
#include "app.h"
#include "hw.h"
#include "keys.h"
#include "lcd.h"
#include "library.h"
#include "load.h"
#include "player.h"
#include "settings.h"
#include "ui.h"
/* What draws the liquid is a file of its own: it lies where the storages read ahead, until one of them does so again (drawer()) */
#ifdef SIM
#define LIQUID_DRAWS __attribute__((noinline, section("at_liquid")))
#else
#define LIQUID_DRAWS __attribute__((noinline, section(".charge_draws")))
#endif
#define NX 20 /* cells of 6.4 pixels */
#define NY 25
#define MOST 1376
#include "liquid_light.h"
#define NEON_DRAWN
#define NEON_PEN { 8, 8, 0, 0, 7 }, { 24, 24, 0, 0, 7 }, { 27, 2, 5, 30, 0 } /* % */
#define NEON_FIRST PENS, PENS + 3
#include "neon.h"
static void gem_dot(int x, int y, int k);
#define SOLID_DOT gem_dot
#include "solid.h"
#define abs __builtin_abs
#define HELD_RAW /* liquid_raw is to be read by USB while the player is tilted: docs/dev/liquid.md */
#include "held.h"

#define PIECE_MS 16            /* a step; two of them, and there is a picture */
#define G 148                  /* what the pull of the earth adds to the speed in one: as if the display was a window nearly a meter high */

static uint8_t ready;          /* the steps are done, and the picture is next */
static uint32_t due, begun, beat, looked, stirs, dims;
static uint32_t out;           /* the cable is out since then */
static uint32_t any;           /* anything */
static int volts;              /* what the battery had in the last seconds, on an average: 16 times battery_raw() */
static int full;               /* per cent */
static uint32_t full_t;        /* since then it is all */
static int minute;             /* of the day; -1: the clock is not set */
static int light;              /* how bright the display is: 1 to 10, as set.backlight */
static int bend;               /* how far what lies in the liquid seems to be pushed aside by its flow, in 256ths of a pixel */

static uint32_t dice(void) { return any = any * 1664525u + 1013904223u; }

/* ---- how much there is ---- */
/* What is known is the voltage of the battery, where the original system has five steps (bat_tab in ui.c). Between two of them this goes on
 * evenly, and never leaves the step that the title line and Settings show. */
static int percent(void)
{
	static const int16_t from[] = { 650, 714, 757, 776, 788, 829 }; /* there battery_look() goes up a step, but for the first */
	int step = battery_now >> 1;
	if (step > 4)
		return 100;
	int p = (volts - from[step] * 16) * 20 / ((from[step + 1] - from[step]) * 16);
	return step * 20 + (p < 0 ? 0 : p > 19 ? 19 : p);
}
/* Nothing: a puddle, 8 pixels deep. All: 88 of 100 parts of the display, so there always is a surface to be seen */
#define A_ROW (NX * NY * 25 / 8 * 256 / LCD_H) /* so many drops are a row of pixels, times 256 */
static int drops_for(int p) { return (8 * 256 + 340 * p) * A_ROW >> 16; }
static int surface_at(int p) { return LCD_H - 8 - (340 * p >> 8); } /* where it is then, in pixels */

/* ---- where it comes in, and goes out ---- */
enum { IN_X = SOCKET_X * NX * ONE / LCD_W, IN_Y = SOCKET_Y * NY * ONE / LCD_H, JET = 3 * ONE };

/* So many drops come in with this step, one behind the other. */
static void flow_in(int n)
{
	for (; n > 0 && drops < MOST; n--) {
		struct drop *d = &drop[drops++];
		uint32_t a = dice();
		int far = EDGE + (int)(a >> 21) * JET / 2048, side = ((int)(a >> 10 & 2047) - 1024) * 5 / 8;
		d->x = (uint16_t)least(NX * ONE - EDGE, most(EDGE, IN_X + SOCKET_RIGHT * far + SOCKET_DOWN * side));
		d->y = (uint16_t)least(NY * ONE - EDGE, most(EDGE, IN_Y + SOCKET_DOWN * far + SOCKET_RIGHT * side));
		d->u = (int16_t)(SOCKET_RIGHT * JET);
		d->v = (int16_t)(SOCKET_DOWN * JET);
	}
}

static void flow_out(void)
{
	for (int i = 0, n = 22; i < drops && n; i++)
		if (abs(drop[i].x - IN_X) < 3 * ONE && abs(drop[i].y - IN_Y) < 2 * ONE) {
			drop[i--] = drop[--drops];
			n--;
		}
	pull.x = -SOCKET_RIGHT * 2 * ONE_G + pull.x / 2;
	pull.y = -SOCKET_DOWN * 2 * ONE_G + pull.y / 2;
}

/* A push from there, or from anywhere on the ground: it lifts the surface a little */
static void push(int x, int y, int hard)
{
	for (struct drop *d = drop, *end = d + drops; d < end; d++) {
		int near = 5 * ONE - abs(d->x - x) - abs(d->y - y) / 2;
		if (near > 0) {
			near = near * hard >> 12;
			d->u = (int16_t)fast(d->u - (low.x * near >> 8));
			d->v = (int16_t)fast(d->v - (low.y * near >> 8));
		}
	}
}

/* ---- bubbles ---- */
#define BUBBLES 10
static struct bubble { int16_t x, y, r, age; } bubble[BUBBLES]; /* in 16ths of a pixel; r = 0: none */

static void bubbles_begin(int n, int x, int y)
{
	for (struct bubble *b = bubble; b < bubble + BUBBLES && n; b++)
		if (!b->r) {
			uint32_t a = dice();
			*b = (struct bubble){ (int16_t)(x + (int)(a >> 24) - 128), (int16_t)y, (int16_t)(20 + (a >> 16 & 31)), (int16_t)(a >> 10 & 63) };
			n--;
		}
}

static void bubbles_rise(const struct grid *g, const uint16_t *mass)
{
	for (struct bubble *b = bubble; b < bubble + BUBBLES; b++) {
		if (!b->r)
			continue;
		int n = ((b->y * 5 >> 9) + 1) * SIDE + (b->x * 5 >> 9) + 1, up = 12 + b->r / 2, side = sine(b->age * 3000) * b->r >> 17;
		b->age++;
		if (n < SIDE || n >= CELLS - SIDE || mass[n] < HALF) { /* it is out */
			b->r = 0;
			continue;
		}
		b->x = (int16_t)least(LCD_W * 16 - b->r, most(b->r, b->x + ((low.y * side - low.x * up + g->u[n].is.now * 13) >> 8)));
		b->y = (int16_t)(b->y + ((-low.x * side - low.y * up + g->v[n].is.now * 13) >> 8));
	}
}

static LIQUID_DRAWS void bubbles_draw(int y0)
{
	uint32_t white = apart(T->text);
	for (const struct bubble *b = bubble; b < bubble + BUBBLES; b++)
		for (int y = most(y0, (b->y - b->r) / 16 - 1); b->r && y < y0 + STRIP_H && y <= (b->y + b->r) / 16 + 1; y++)
			for (int x = most(0, (b->x - b->r) / 16 - 1); x < LCD_W && x <= (b->x + b->r) / 16 + 1; x++) {
				int u = x * 16 + 8 - b->x, v = y * 16 + 8 - b->y, edge = 14 - abs(root(u * u + v * v) - b->r + 8);
				int k = edge > 0 ? edge * (12 - (u * low.x + v * low.y) * 6 / (256 * b->r)) / 16 : 0; /* brighter where the light comes from */
				add_light(&strip[(y - y0) * LCD_W + x], white, least(k, 16));
			}
}

/* ---- the figures: how far each place is from the middle of their lines ---- */
/* LOWER: from the middle to the lower edge of the time below them; GLOWS: their light reaches so far, in 8ths of a pixel */
enum { HIGH = 30, SMALL = 15, AROUND = 6, TALL = (HIGH + 2 * AROUND) / 2 + 1, WIDE = 53, MINUTES = 1000, LOWER = TALL + 10, GLOWS = 40 };
static uint8_t tube[TALL][WIDE]; /* every second pixel; in 8ths of a pixel, 32 = there */
static int tube_x, tube_y;     /* where that is: the left edge; and the middle, in 16ths of a pixel */
static int said;               /* what they say: per cent, or MINUTES and more: the time */
static char words[TR_ROOM];    /* the same as a text: "48", or "10:08 pm" */
static const char *behind;     /* so much of it is small, at their foot: " pm" */
static int behind_x;
static uint8_t below;          /* they stand below the solid, not above it */
static int away;               /* how far they are gone: 16 = not to be seen */

static void draw(const struct line *l, int n, int left, int top, int w, int h, int wide, uint16_t c, int shine)
{
	(void)c; (void)shine; (void)top; (void)h;
	for (int y = 0; y < TALL; y++)
		for (int x = most(0, (left - AROUND) / 2); x <= (left + w + AROUND) / 2 && x < WIDE; x++) {
			int d = 999;
			for (int k = 0; k < n; k++)
				d = least(d, distance(&l[k], x * 32, y * 32));
			tube[y][x] = (uint8_t)least(tube[y][x], byte((d - wide + 32) / 2));
		}
}

_Static_assert(COLON == ':' - '0', "the colon comes after the nine, in both");
static void figures_make(void)
{
	const char *c = words;
	int x = AROUND, time = said - MINUTES; /* below 0: it is not the time, but per cent */
	if (time < 0)
		num_str(words, (uint32_t)said);
	else
		clock_full(words, time);
	memset(tube, 255, sizeof(tube));
	for (; *c > ' '; c++) {
		int colon = *c == ':';
		sign(*c - '0', x * 16, AROUND * 16, HIGH * 4, 21, 0, 0);
		wdt_feed();
		x += colon ? 9 : HIGH / 2 + 7;
	}
	if (time < 0) {
		sign(SIGNS, (x - 3) * 16, (AROUND + HIGH - SMALL) * 16, SMALL * 8, 13, 0, 0);
		x += SMALL + 4;
	}
	behind = c;
	tube_x = (LCD_W - (x - 7 + AROUND) - g_width(&f_body, c)) / 2;
	behind_x = tube_x + x - 4;
}

/* Small below them: the time, as long as they are the per cent. In turns with it, and alone below a large time: when the next alarm rings, if that is
 * within a day. So whoever puts the player beside the bed sees that it is on */
static void small_line(int y, int seen, uint32_t moment)
{
	char s[TR_ROOM];
	int at = clock_now(), wait = alarm_wait(), rings = (unsigned)wait < 1440, large = full >= 100;
	uint16_t c = g_mix(below ? T->accent : T->bg, below ? paper ? T->bg : T->text : T->dim, seen * 10 / 16);
	g_text(&f_body, behind_x, y - LOWER + HIGH / 2 - 3, behind, c);
	if (!large)
		rings &= (int)(moment >> 12); /* four seconds each */
	if (rings)
		at = (at + wait) % 1440;
	else if (large || at < 0)
		return;
	clock_full(s, at);
	int x = (LCD_W - g_width(&f_body, s)) / 2 + rings * 7;
	g_text(&f_body, x, y, s, c);
	if (rings)
		g_icon(&s_bell, x - 15, y, c);
}

static void figures_draw(const struct body *b, const struct light *l, int y0, uint32_t moment)
{
	uint32_t core = apart(T->text), shine = apart(T->accent), in = apart(paper ? T->bg : T->text), shade = apart(paper ? T->accent : T->surface);
	int middle = tube_y >> 4, seen = 16 - away;
#ifdef SIM
	sim_note(words);
#endif
	for (int y = most(y0, middle - TALL + 1); y < y0 + STRIP_H && y < middle + TALL - 1 && seen; y++) {
		int v = y - middle + TALL - 1, aside = bend / 16 + (sine((int)(y * 1700 + moment * 26)) >> 11);
		const uint8_t *row = tube[v >> 1];
		uint16_t *p = &strip[(y - y0) * LCD_W + tube_x + 2];
		for (int u = 2; u < 2 * WIDE - 4; u++, p++) {
			if (row[u >> 1] > 16 + GLOWS + 24) /* no line is near, even if it is bent */
				continue;
			int under = least(16, most(0, body_at(b, l, tube_x + u, y) - SURFACE + 8)), at = u * 16 + (aside * under >> 4), part = at & 31;
			if ((unsigned)at >= (WIDE - 1) * 32) /* beside the picture of them: no line is there either */
				continue;
			const uint8_t *f = row + (at >> 5), *g = v & 1 ? f + WIDE : f;
			int d = (((f[0] + g[0]) * (32 - part) + (f[1] + g[1]) * part) >> 6) - 16; /* in 8ths of a pixel from the edge of the lines */
			if (d > GLOWS)
				continue;
			int near = d < 0 ? GLOWS : GLOWS - d;
			if (under < 16)
				add_light(p, shine, (near * near * 9 >> 11) * (16 - under) * seen >> 8);
			if (under) /* in the liquid they lie in a little shade, so one can read them anywhere */
				add_light(p, shade, (near * 9 / GLOWS) * under * seen >> 8);
			if (d < 4)
				add_light(p, under > 8 ? in : core, least(16, 8 - 2 * d) * seen >> 4);
		}
	}
	small_line(middle + LOWER - 13, seen, moment);
}

/* ---- the solid that floats in it ---- */
#define REACH 21               /* from its middle to its corners, in pixels */
enum { SPINS = 200, LEANS = 4200 }; /* a turn is 65536: so much of one with each picture, when nothing moves it; and so far it leans towards whoever looks */
struct turn { int is, by; };
/* Where it is, in pixels; how fast, in pixels a step; how it is turned, and how fast that changes */
static struct { float x, y, u, v; struct turn spin, lean, roll; } gem;
static uint8_t whole, gleams;  /* 1: the solid for a battery that is full; how much light it has, 16 = all */
static const struct body *seen_in;
static const struct light *seen_by;

static void turns(struct turn *t, int push, int loose)
{
	t->by = within(t->by + push - t->by / loose, 5000);
	t->is += t->by;
}

/* It bounces off a wall. One that has come too far beyond is pushed back within a few pictures, and does not leap */
static void walls(float *at, float *by, float from, float to)
{
	float over = *at < from ? *at - from : *at > to ? *at - to : 0;
	if (*by * over > 0)
		*by *= -.4f;
	*at -= over > 6 ? 6 : over < -6 ? -6 : over;
}

static void gem_moves(const struct grid *g, const uint16_t *mass)
{
	/* what of it is in the liquid, and how that flows there */
	float in = 0, all = 0, u = 0, v = 0, round = 0;
	for (int n = 0; n < NX * NY; n++) {
		float x = ((float)(n % NX) + .5f) * 6.4f - gem.x, y = ((float)(n / NX) + .5f) * 6.4f - gem.y;
		int c = (n / NX + 1) * SIDE + n % NX + 1;
		if (x * x + y * y > REACH * REACH)
			continue;
		float m = (float)least(mass[c], FULL) / FULL, a = (float)g->u[c].is.now * (6.4f / ONE), b = (float)g->v[c].is.now * (6.4f / ONE);
		all += 1;
		in += m;
		u += m * a;
		v += m * b;
		round += m * (x * b - y * a);
	}
	float s = all > 0 ? in / all : 0;
	float falls = (1 - 2 * s) / (1 + 3 * s) * (G * 6.4f / ONE / ONE_G); /* it lies half in, half out; and has to move the liquid along */
	if (in > 0) {
		u /= in;
		v /= in;
		round /= in * REACH * REACH / 3;
	}
	for (int k = 0; k < 2; k++) {
		gem.u += (float)pull.x * falls + (u - gem.u) * s * .16f;
		gem.v += (float)pull.y * falls + (v - gem.v) * s * .16f;
		gem.x += gem.u;
		gem.y += gem.v;
	}
	gem.u += (LCD_W / 2 - gem.x) * .0015f; /* gently to the middle */
	walls(&gem.x, &gem.u, REACH, LCD_W - REACH);
	/* never over the figures: there is a wall around them. When they change sides it pushes it out of the way, before they are to be seen again */
	int middle = tube_y >> 4;
	if (below)
		walls(&gem.y, &gem.v, REACH - 2, (float)(middle - TALL + 4 - REACH));
	else
		walls(&gem.y, &gem.v, (float)(middle + (minute < 0 ? TALL - 4 : LOWER) + REACH), LCD_H - REACH + 2);
	/* it spins slowly; its axis comes back to upright, as the room is; what flows past it turns it, and what shakes it lets it tumble */
	int sx = pull.x - slow.x, sy = pull.y - slow.y, c = sine(gem.roll.is + 16384), t = sine(gem.roll.is);
	turns(&gem.spin, SPINS / 32 + sx / 24 + (int)((u - gem.u) * 60), 32);
	turns(&gem.lean, sine(LEANS - gem.lean.is) / 160 + sy / 24, 24);
	turns(&gem.roll, -(low.x * c + low.y * t) / 256 / 160 + (int)((round * 20861 - (float)gem.roll.by) * s * .1f) + sx / 40, 24);
	int wants = full >= 100;
	gleams = (uint8_t)(whole == wants ? least(16, gleams + 1) : most(0, gleams - 1));
	if (!gleams)
		whole = (uint8_t)wants;
}

/* A dot of it, lit by k of 32. What is in the liquid is seen a little larger there, and wavers: it lies between two pixels */
static void gem_dot(int x, int y, int k)
{
	int under = least(16, (body_at(seen_in, seen_by, x, y) - SURFACE + 6) * 2);
	if (under < 4) {
		solid_dot(x, y, k);
		return;
	}
	int at = x * 16 + ((x * 16 - (int)(gem.x * 16)) * under >> 7) + (sine(y * 2600 + (int)due * 26) * under >> 14), part = at & 15;
	at >>= 4;
	if ((unsigned)at < LCD_W - 1) {
		uint16_t *p = &strip[(y - g_y0) * LCD_W + at];
		uint32_t c = apart(paper ? T->bg : g_mix(T->glow, T->text, 8));
		k = least(32, k * 3 / 2);
		add_light(p, c, k * (16 - part) >> 5);
		add_light(p + 1, c, k * part >> 5);
	}
}

static void gem_draw(const struct body *b, const struct light *l, int y0)
{
	seen_in = b;
	seen_by = l;
	if ((unsigned)((int)gem.y + REACH + 4 - y0) < STRIP_H + 2 * (REACH + 4)) /* a part of it is in this strip */
		solid(whole ? RHOMBIC : TESSERACT, (int)(gem.x * 16), (int)(gem.y * 16), REACH * 16, gem.spin.is, gem.lean.is, gem.roll.is, gleams);
}

/* Is what draws it still there (LIQUID_DRAWS)? If a storage was read meanwhile it is not, and is read again. 0 = it cannot be */
static __attribute__((noinline)) int drawer(void)
{
	enum { DRAWS = 3 }; /* another number than those of figures() in shell/choices.c */
	if (disk_holds(0) != DRAWS && !(load("NOCCHARDCOD", disk_lend(), DISK_LENT) && disk_holds(DRAWS)))
		return 0;
	return 1;
}

/* ---- one round ---- */
static __attribute__((noinline)) void move(uint32_t now, int steps)
{
	struct grid g;
	int there = drops_for(full), ms = (int)(now - begun);
	for (; steps--; ms += PIECE_MS) {
		if (out)
			flow_out();
		else {
			int long_ = least(1500, 300 + there); /* so many ms it takes to fill it */
			flow_in(least(24, (ms < long_ ? there * ms / long_ : there) - drops));
		}
		step(&g, pull.x * G >> 12, pull.y * G >> 12);
		sim_drops(out ? -1 : there);
		wdt_feed();
	}
	if (!drawer())
		return; /* and picture() ends the page */
	const uint16_t *mass = weigh();
	bubbles_rise(&g, mass);
	gem_moves(&g, mass);
	int side = 0;
	for (int i = 4; i < NX - 2; i++)
		side += g.u[((tube_y >> 4) * NY / LCD_H + 1) * SIDE + i].is.now;
	bend += (within(side / 8, 40 * 16) - bend) / 4;
}

/* What the figures say, and where they stand: above the solid as long as there is little, and below it once there is much */
static void figures_move(uint32_t now)
{
	int is = least(full, full * drops / drops_for(full)), side = full >= 50, to = surface_at(full);
	if (minute >= 0 && now - full_t > 6000 && now - moved > 3000 && !out)
		is = MINUTES + minute;
	int other = side != below || ((is - MINUTES) ^ (said - MINUTES)) < 0; /* on the other side, or the other kind */
	away = other ? least(16, away + 2) : most(0, away - 1);
	if (away == 16) {
		below = (uint8_t)side;
		tube_y = 0;
	}
	if (is != said && (away == 16 || !other)) {
		said = is;
		figures_make();
	}
	to = below ? most(LCD_H / 2 + 6, to + REACH + TALL - 2) : least(LCD_H / 2 - 6, to - REACH - 4 - (minute < 0 ? TALL - 4 : LOWER));
	tube_y += tube_y ? (to * 16 - tube_y) / 24 : to * 16;
}

static void picture(uint32_t now)
{
	if (!drawer()) {
		app_busy = APP_OVER;
		return;
	}
	struct look look;
	struct light l;
	struct body b;
	struct sun sun = { low.x, low.y };
	int ring = (int)(now - beat);
	struct glow glow = { IN_X / ONE, IN_Y / ONE, ring / 5, full < 100 && !out ? least(64, 24 + most(0, 64 - ring / 24)) : 0 };
	colors(&look);
	paper = look.paper;
	measure(&l, sun, glow, now);
	wdt_feed();
	melt(&b, &l);
	for (int y = 0; y < LCD_H; y += STRIP_H) {
		wdt_feed();
		g_strip(0, LCD_W, y, STRIP_H);
		paint(&look, &l, &b, y, sun);
		sparks(&l, &b, y, now / 4);
		bubbles_draw(y);
		gem_draw(&b, &l, y);
		figures_draw(&b, &l, y, now);
		lcd_blit(0, y, LCD_W, STRIP_H, strip);
	}
}

/* As bright as it was chosen for a minute, and whenever it is moved. Then slowly down to a third of that, and at night as far as it goes: many
 * charge it beside the bed */
static void shine(uint32_t now)
{
	int night = minute >= 0 && (unsigned)(minute - 7 * 60) >= 15 * 60; /* until seven, and from ten on */
	int to = now - moved <= 60000 ? set.backlight : night ? 1 : (set.backlight + 2) / 3;
	if (light != to && now - dims > (light > to ? 1200u : 30u)) {
		dims = now;
		light += light < to ? 1 : -1;
		backlight_on((uint8_t)light);
	}
}

/* Now and then something stirs in it: a push from the ground, a bubble, and by chance a larger wave */
static void chance(uint32_t now)
{
	if (now - beat > 5000 && !out) {
		beat = now;
		if (full < 100) { /* something flows in */
			push(IN_X, IN_Y, 900);
			bubbles_begin(3, SOCKET_X * 16, SOCKET_Y * 16 - 64);
		}
	}
	if ((int)(now - stirs) > 0) {
		uint32_t a = dice();
		int side = ((int)(a >> 24) - 128) * 9 * ONE / 128;
		int x = NX * ONE / 2 + (low.x * (NX * ONE / 2) >> 8) + (low.y * side >> 8);
		int y = NY * ONE / 2 + (low.y * (NY * ONE / 2) >> 8) - (low.x * side >> 8);
		stirs = now + 1500 + (a >> 12 & 4095);
		if (full >= 100) {
			push(x, y, 100 + (int)(a >> 4 & 255));
			bubbles_begin(1, x / 20 - x / 640, y / 20 - y / 640);
			if (!(a & 7))
				heaves = 32;
		}
	}
}

static void tick(void)
{
	uint32_t now = clock_ms();
	int late = (int)(now - due), steps = 2;
	if (late < 0 && !ready)
		return;
	if (sounding() || *toast || (out && (now - out > 900 || drops < 30))) { /* a card that has come has a message, too */
		app_awake();
		app_busy = APP_OVER;
		return;
	}
	if (ready) {
		ready = 0;
		picture(now);
		return;
	}
	if (late >= 2 * PIECE_MS) { /* something else took its time: it gets slower, but never leaps */
		due = now;
		steps = 4;
	}
	due += 2 * PIECE_MS;
	if (!usb_powered() && !out)
		out = moved = now;
	held(now, now - begun > 1000);
	if (now - looked >= 250) {
		looked = now;
		volts += (int)battery_raw() - volts / 16;
		full = most(full, percent());
		minute = clock_now();
		if (full < 100 || now - begun < 2500)
			full_t = now;
	}
	shine(now);
	chance(now);
	figures_move(now);
	move(now, steps);
	ready = 1;
}

static void scene(void) { }

static int key(int k)
{
	(void)k;
	return 0;
}

static int open(void)
{
	battery_now |= 1; /* it may have come in after the last look at that */
	app_full = 1;
	any = begun = due = looked = full_t = stirs = clock_ms();
	held_begin(begun);
	beat = begun - 1000;
	volts = 16 * (int)battery_raw();
	full = percent();
	minute = clock_now();
	said = -1;
	below = full >= 50;
	light = set.backlight;
	gem.x = SOCKET_X;
	gem.y = below ? REACH : LCD_H - REACH;
	gem.lean.is = LEANS;
	whole = full >= 100;
	return drawer();
}

static void close(void)
{
	held_end();
	if (light != set.backlight)
		backlight_on(set.backlight);
	disk_lend(); /* nobody else asks for what is there now */
}

APP_HEAD app_charge = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 1 };
