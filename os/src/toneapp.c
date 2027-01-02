/* Equalizer: the curve of what is done to the sound, with a handle for each of its bands, and dim behind it the music itself.
 * Prev / Next go from the name of the sound to the handles, M / Down change what is chosen, Play compares with and without.
 * See app.h, and eq.h for the sound. */
#include <string.h>
#include "app.h"
#include "ui.h"
#include "keys.h"
#include "eq.h"
#include "player.h"
#include "radio.h"
#include "settings.h"
#include "hw.h"

#define TOP 19 /* rows TOP to END - 1 move with the music */
#define END 106
#define MID 62 /* here nothing is changed */
#define RAIL 27 /* the handles go from here to as far below MID */
#define PER_DB 3.3f
#define FIRST 14 /* the lowest handle, and one every APART pixels */
#define APART 25
#define TALL 58 /* the spectrum, at its highest */
#define LESS(a, b) ((a) < (b) ? (a) : (b))

static int at;             /* what M and Down change: 0 = which sound it is, or a handle */
static uint32_t rate;      /* of the music, and so of the curve */
static int bands;          /* the higher ones do nothing at a low rate */
static float now[LCD_W], goal[LCD_W]; /* the curve in pixels above MID, as it is shown and where it is going */
static float knob[TONE_BANDS], lit[TONE_BANDS]; /* the handles, and how much each is the chosen one */
static float level[NBANDS];
static int still, bent, rails; /* nothing moves; the curve does; the rails of the handles become brighter or darker */
static uint32_t then;      /* the last picture was begun */
static int row = END;      /* where it goes on */

/* the picture that is being drawn, for each column */
static int16_t line[LCD_W], crest[LCD_W]; /* in eighths of a pixel */
static uint8_t lean[LCD_W];               /* how much nearer a steep line is than it is above or below, of 64 */
static uint8_t from[LCD_W], to[LCD_W];    /* the rows it lights */
static uint16_t deep[LCD_W];              /* light between the line and MID, for each row away from there */
static uint32_t warm[33], cool[17];       /* light from none over the first colour to white, and to the second colour, as spread() */
static int paper;                         /* dark on light: colours the page, as light would not show */
#define REACH 40 /* quarters of a pixel from the line to where its glow ends */

/* ---------- the curve ---------- */

static float decibels(float power)
{
	union { float f; uint32_t u; } v = { power };
	int e = (int)(v.u >> 23) - 127;
	v.u = (v.u & 0x7fffff) | 0x3f800000;
	return 3.0103f * ((float)e + (2 - v.f / 3) * v.f - 5.f / 3);
}

/* Where the curve is to go: from 28 Hz at the left edge, an octave every 12.7 pixels. */
static void aim(void)
{
	struct tone_shape s;
	float f = 27.97f * 3.1415927f / (float)rate;
	bands = tone_shape(&s, tone_off ? 0 : set.tone, rate);
	for (int x = 0; x < LCD_W; x++, f *= 1.05604f) {
		float a = f > 1.5f ? 1.5f : f, y = a * a;
		a *= 1 - y / 6 * (1 - y / 20 * (1 - y / 42 * (1 - y / 72))); /* its sine */
		goal[x] = PER_DB * decibels(tone_power(&s, a / g_root(1 - a * a)));
	}
}

/* 1 = it has moved */
static int ease(float *v, float to, float k)
{
	float d = to - *v;
	*v = d < .06f && d > -.06f ? to : *v + d * k;
	return d != 0;
}

/* Moves everything on by the time that has passed since the last picture. 0 = there was nothing to move */
static int step(const int *bar)
{
	uint32_t t = clock_ms(), ms = t - then > 100 ? 100 : t - then;
	float k = (float)ms / ((float)ms + 55), rise = (float)ms / ((float)ms + 20), fall = (float)ms / ((float)ms + 160);
	int moves = 0;
	bent = rails = 0;
	if (tone_rate() && tone_rate() != rate) {
		rate = tone_rate();
		aim();
	}
	for (int x = 0; x < LCD_W; x++)
		bent |= ease(&now[x], goal[x], k);
	for (int i = 0; i < TONE_BANDS; i++) {
		bent |= ease(&knob[i], PER_DB * TONE_DB * (float)tone_band(set.tone, i), k);
		rails |= ease(&lit[i], i == at - 1, k);
	}
	for (int i = 0; i < NBANDS; i++) {
		float to = bar ? (float)bar[i] * (TALL / 255.f) : 0;
		moves |= ease(&level[i], to, to > level[i] ? rise : fall);
	}
	then = t;
	still = !(moves | bent | rails);
	return !still;
}

/* one pitch of the spectrum, evened out with those beside it; beyond the ends it goes down slowly */
static float pitch(int i)
{
	if (i < 0)
		return pitch(0) * (float)(8 + i) / 8;
	if (i > NBANDS - 1)
		return pitch(NBANDS - 1) * (float)(NBANDS + 7 - i) / 8;
	return (level[i ? i - 1 : 0] + 2 * level[i] + level[i < NBANDS - 1 ? i + 1 : i]) / 4;
}

/* the height of the spectrum at column x: a smooth line through the pitches */
static float height(int x)
{
	float p = ((float)x - 12.4f) * (1 / 4.446f);
	int i = (int)(p + 8) - 8;
	float a = pitch(i - 1), b = pitch(i), c = pitch(i + 1), d = pitch(i + 2);
	p -= (float)i;
	return b + .5f * p * (c - a + p * (2 * a - 5 * b + 4 * c - d + p * (3 * (b - c) + d - a)));
}

#define CHANNELS 0x07e0f81fu /* green, red and blue with room between them, to count with all at once */
#define HALF 0x02008010u /* half a step of each: what is cut off would be missing in all three, and a little light on paper would be gray */
static inline uint32_t spread(uint16_t c) { return (c | (uint32_t)c << 16) & CHANNELS; }

/* Returns the first row that will look different. */
static int prepare(void)
{
	static int all_was = TOP, music_was = TOP, turn;
	int all = END, music = END, first;
	uint16_t c = T->accent;
	paper = on_paper();
	if (!paper && (c >> 11) + (c >> 5 & 63) + (c & 31) > 100) /* nearly white: it would not look like a glow */
		c = g_mix(0, c, 9);
	for (int i = 0; i <= 16; i++) {
		warm[i] = spread(g_mix(0, c, i));
		warm[16 + i] = spread(g_mix(c, T->text, i));
		cool[i] = spread(g_mix(0, T->glow, i));
	}
	for (int x = 0; x < LCD_W; x++) {
		float s = (now[x < LCD_W - 1 ? x + 1 : x] - now[x ? x - 1 : x]) * .5f, up = now[x] < 0 ? -now[x] : now[x];
		line[x] = (int16_t)((MID - now[x]) * 8);
		lean[x] = (uint8_t)(64 / g_root(1 + s * s));
		deep[x] = (uint16_t)(9000 / (up > 1 ? up : 1));
		crest[x] = (int16_t)((END + 2 - height(x)) * 8);
		int reach = REACH * 128 / lean[x], a = (line[x] - reach) / 8, b = (line[x] + reach) / 8 + 1;
		from[x] = (uint8_t)(a < TOP ? TOP : a > MID ? MID : a);
		to[x] = (uint8_t)(b > END ? END : b < MID ? MID : b);
		all = LESS(all, from[x]);
		music = LESS(music, (crest[x] >> 3) + 1);
	}
	for (int i = 0; i < TONE_BANDS; i++)
		all = LESS(all, MID - (int)knob[i] - 14);
	all = LESS(all, music);
	first = LESS(all, all_was);
	if (rails)
		first = LESS(first, RAIL);
	else if (!bent && ++turn % 3) /* only the music has moved; the glow of the handles goes with it, but not that often */
		first = LESS(music, music_was);
	all_was = all;
	music_was = music;
	return first < TOP ? TOP : first;
}

/* ---------- drawing ---------- */

#define QUICK __attribute__((optimize("O2"))) /* these take most of the time */
#define PART static inline __attribute__((always_inline))

/* a/32 of colour c over v, both as spread() */
PART uint32_t over(uint32_t v, uint32_t c, unsigned a) { return (v * (32 - a) + c * a + HALF) >> 5 & CHANNELS; }
PART void put(uint16_t *p, uint32_t v) { *p = (uint16_t)(v | v >> 16); }

/* light on one pixel, in quarters: k of the first colour, s of the second */
PART void add(uint16_t *p, unsigned k, unsigned s, int inked)
{
	uint32_t v = spread(*p), full = 0x08010020;
	k = k > 128 ? 32 : k / 4;
	if (inked) {
		v = over(over(v, cool[16], s / 2), warm[16], k);
	} else {
		v += warm[k] + cool[s / 4];
		full &= v | v >> 1; /* a channel that runs over becomes full */
		if (full)
			v |= full - (full >> 5);
		v &= CHANNELS;
	}
	put(p, v);
}

/* Rows y to end - 1 of a column: the music, and with `lit` also the glow of the line and what lies between it and the middle. */
PART void span(int x, int y, int end, int lit, int inked)
{
	static const uint8_t halo[REACH] = { 128, 122, 104, 80, 58, 46, 40, 36, 33, 30, 27, 25, 23, 21, 19, 18, 16, 15, 14, 13, 12, 11, 10, 9, 8, 8, 7, 6, 6, 5, 5, 4, 4, 3, 3, 2, 2, 2, 1, 1 };
	y = y < g_y0 ? g_y0 : y;
	end = end > g_y1 ? g_y1 : end;
	if (y >= end)
		return;
	int s = y * 8 - crest[x], d = y * 8 - line[x], near = lean[x], fill = deep[x], noise = x & 1 ? 2 : 0;
	for (uint16_t *p = &strip[(y - g_y0) * LCD_W + x]; y < end; y++, p += LCD_W, s += 8, d += 8) {
		unsigned k = 0, m = 0, n = (unsigned)(y & 1 ? 3 - noise : noise);
		if (lit) {
			int high = MID - y, far = (d < 0 ? -d : d) * near >> 7; /* in quarters of a pixel */
			if ((d > 0) == (high > 0))
				k = (unsigned)((high < 0 ? -high : high) * fill) >> 8;
			if (far < REACH)
				k += halo[far];
		}
		if (s > 0) { /* it comes out of the dark below */
			m = (unsigned)(s < 8 ? s * 5 : 40 - (s >> 4));
			if (y > END - 48)
				m = m * (unsigned)(END - y) * 85 >> 12;
		} else if (!k) {
			continue;
		}
		add(p, k + n, m + n, inked);
	}
}

QUICK static void glow(int inked)
{
	for (int x = g_x0; x < g_x1; x++) {
		int music = (crest[x] >> 3) + 1;
		if (music < from[x])
			span(x, music, from[x], 0, inked);
		span(x, from[x], to[x], 1, inked);
		span(x, music > to[x] ? music : to[x], END, 0, inked);
	}
}

/* a handle: how far it is from the middle, and whether it is the chosen one; pale when it does nothing now */
QUICK static void handle(int i)
{
	int pale = tone_off || i >= bands;
	float f = lit[i], big = 2.6f + 2.4f * f, far = 9 + 7 * f, bright = pale ? 20 : 24 + 48 * f + level[(i * 23 + 2) / 4] * .6f; /* and with the music */
	float seen = far * (1 - g_root(4 / bright)), cx = (float)(FIRST + i * APART), cy = MID - knob[i];
	for (int y = cy - seen < TOP ? TOP : (int)(cy - seen); y <= (int)(cy + seen) + 1; y++) {
		float dy = (float)y - cy, wide = seen * seen - dy * dy;
		uint16_t *p = g_line(y);
		if (!p || wide <= 0)
			continue;
		wide = g_root(wide);
		for (int x = (int)(cx - wide) + 1; x <= (int)(cx + wide); x++) {
			float dx = (float)x - cx, r = g_root(dx * dx + dy * dy), g = 1 - r / far;
			int k = (int)((big + .5f - r) * 16);
			if (x < g_x0 || x >= g_x1)
				continue;
			add(&p[x], (unsigned)(g * g * bright), 0, paper);
			if (k > 0)
				p[x] = g_mix(p[x], T->text, (k > 16 ? 16 : k) >> pale);
		}
	}
}

static void graph(void)
{
	if (!g_hit(TOP, END - TOP))
		return;
	for (int i = 0; i < TONE_BANDS; i++) { /* the rails of the handles */
		g_alpha = 3 + (int)(5 * lit[i]);
		g_rrect(FIRST + i * APART - 1, RAIL, 3, 2 * (MID - RAIL) + 1, 1, T->line);
	}
	g_alpha = 8;
	g_rect(4, MID, LCD_W - 8, 1, T->line);
	g_alpha = 16;
	if (paper)
		glow(1);
	else
		glow(0);
	for (int i = 0; i < TONE_BANDS; i++)
		if (g_hit(MID - (int)knob[i] - 18, 36))
			handle(i);
}

/* "+4.5" */
static char *amount(char *b, int steps)
{
	int v = (steps < 0 ? -steps : steps) * (int)(TONE_DB * 10);
	b[0] = steps < 0 ? '-' : '+';
	num_str(b + !!steps, (uint32_t)v / 10);
	size_t n = strlen(b);
	b[n] = '.';
	b[n + 1] = (char)('0' + v % 10);
	b[n + 2] = 0;
	return b;
}

/* it does nothing to the sound */
static int flat(void)
{
	int any = 0;
	for (int i = 0; i < TONE_BANDS; i++)
		any |= tone_band(set.tone, i);
	return !any;
}

/* The last line: Play changes places between the sound and none. At a handle that has to give way to what moves it. */
static void buttons(void)
{
	const char *left = at ? "Move" : flat() ? 0 : tone_off ? tone_name[set.tone] : "Without", *right = at ? "Next" : "Edit";
	int x = at ? 22 : 3;
	if (at)
		ui_button(3, KEY_Y, &k_menu, 0);
	if (left)
		ui_button(x, KEY_Y, at ? &k_vol : &k_play, left);
	if (left && x + g_width(&f_body, left) + g_width(&f_body, right) > 81) /* there is no room for both words */
		right = 0;
	ui_button(-3, KEY_Y, &k_next, right);
}

/* two small triangles: up and down */
static void arrows(int x, int y, uint16_t c)
{
	ui_ways = 2;
	for (int i = 0; i < 4; i++) {
		g_rect(x + 3 - i, y + i, 1 + 2 * i, 1, c);
		g_rect(x + i, y + 7 + i, 7 - 2 * i, 1, c);
	}
}

static void foot(void)
{
	static const char *const word[TONE_BANDS] = { "Deep bass", "Warmth", "Voices", "Clarity", "Sparkle" };
	const char *name = tone_off ? "Without" : tone_name[set.tone];
	char b[8];
	if (!g_hit(END - GLOW, LCD_H))
		return;
	if (at) { /* the light is with the handle, and shines into the picture above */
		int i = at - 1, w = g_width(&f_body, word[i]), v = g_width(&f_body, amount(b, tone_band(set.tone, i))), x = FIRST + i * APART - (w + v + 6) / 2;
		x = x < 12 ? 12 : x > LCD_W - 18 - w - v ? LCD_W - 18 - w - v : x;
		ui_light(x - 9, END, w + v + 24, 17);
		if (!g_hit(END, LCD_H))
			return;
		g_text(&f_body, x, END, word[i], T->sel_text);
		g_text(&f_body, x + w + 6, END, b, T->sel_text);
		ui_center(END + 17, &f_body, name, T->dim);
	} else if (!g_hit(END, LCD_H)) {
		return;
	} else {
		g_text(&f_body, 5, END, "Bass", T->dim);
		ui_center(END, &f_body, "Voices", T->dim);
		g_text(&f_body, LCD_W - 5 - g_width(&f_body, "Treble"), END, "Treble", T->dim);
		ui_light(12, END + 16, 104, 17);
		arrows(103, END + 19, T->sel_text);
		g_text(&f_bold, 64 - g_width(&f_bold, name) / 2, END + 16, name, T->sel_text);
	}
	buttons();
}

static void scene(void)
{
	ui_status("Equalizer", T->dim);
	graph();
	foot();
}

/* ---------- */

static void change(int d)
{
	tone_off = 0;
	if (!at) {
		set.tone = (uint8_t)tone_next(set.tone, -d);
	} else {
		int v = tone_band(set.tone, at - 1) + d;
		if (v > TONE_MOST || v < -TONE_MOST) {
			knob[at - 1] += (float)(4 * d); /* as far as it goes: it springs back */
			return;
		}
		for (int i = 0; i < TONE_BANDS && set.tone != TONE_OWN; i++) /* what was chosen becomes the listener's own */
			set.bands[i] = tone_band(set.tone, i) & 15;
		set.tone = TONE_OWN;
		set.bands[at - 1] = v & 15;
	}
}

/* whoever changes something while the radio plays hears nothing of it, and is told why */
static void heard(void)
{
	if (radio_state != RADIO_OFF)
		app_say("Not for the radio");
}

static int key(int k)
{
	switch (k) {
	case KEY_BACK:
		settings_save();
		return 0;
	case KEY_NEXT:
	case KEY_PREV:
		at = (at + (k == KEY_NEXT ? 1 : TONE_BANDS)) % (TONE_BANDS + 1);
		break;
	case KEY_MENU:
	case KEY_DOWN:
		change(k == KEY_MENU ? 1 : -1);
		heard();
		break;
	case KEY_PLAY:
		if (flat()) {
			app_say("Choose a sound first");
		} else {
			tone_off = !tone_off;
			heard();
		}
		break;
	}
	aim();
	if (still)
		then = clock_ms();
	still = 0;
	app_draw(END - GLOW, LCD_H);
	return 1;
}

static void tick(void)
{
	uint32_t ms, t0 = cycles();
	const int *bar = app_sound(&ms);
	if (row >= END) {
		if ((still && !bar) || !step(bar))
			return;
		row = prepare();
	}
	do {
		app_draw(row, END - row > STRIP_H ? STRIP_H : END - row);
		row += STRIP_H;
	} while (row < END && cycles() - t0 < ms * CYCLES_PER_MS);
}

static int open(void)
{
	rate = 44100;
	then = clock_ms();
	aim();
	prepare();
	return 1;
}

static void close(void) { tone_off = 0; }

APP_HEAD app_tone = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 1 };
