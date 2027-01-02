/* The radio's own picture, in the part of its program with its own screen (radioapp.c). The band is a floor that runs into the depth, with a
 * line for every half megahertz. One stands in the middle of it: what is heard moves on the horizon, and the stations that were found stand
 * there as posts of light, as high as they are strong. On the way to another station the floor runs by.
 * All of it is drawn from `stand`, `wave` and `shown` alone, so a picture that is made in several pieces is one, and at rest nothing is drawn. */
#include "air.h"
#include "app.h"
#include "radio.h"
#define NO_SIGNS
#define NO_ROWS
#define NO_TIME
#include "figures.h"
#include "dial.h"

#define HORIZON 104 /* above it is room for the highest wave and the highest post, and for their light, down from DIAL_Y */
#define FAR     11 /* so many pixels are a megahertz there.. */
#define CLOSE   63 /* ..and at the lower edge of the display */
#define HIGH_UP 11 /* pixels: the highest wave */

static int stand;              /* where one stands in the band, in kHz; 0 = nowhere so far */
static int shown;              /* the number: of the 25 channels a second that a search looks at, every other one */
static int8_t wave[LCD_W + 1]; /* what is heard, in 8ths of a pixel */
static int peak;               /* how loud that was lately */

static int band(int high) { return (high ? regions[set.region].high : regions[set.region].low) * (int)FM_STEP; }
static int goal(void) { return radio_khz ? (int)radio_khz : band(0); }

/* A line crosses this row of pixels, between two places in 64ths of a pixel; k: how bright it is, in 16ths */
static SMALL void crosses(uint16_t *p, int a, int b, uint16_t c, int k)
{
	int from = (a < b ? a : b) - 35, to = (a < b ? b : a) + 35;
	for (int i = from < 0 ? 0 : from >> 6; i < LCD_W && i * 64 < to; i++) {
		int in = (to < i * 64 + 64 ? to : i * 64 + 64) - (from > i * 64 ? from : i * 64);
		mix(&p[i], c, in * k >> 6);
	}
}

/* clear: how bright the beam is on which one stands, 0 to 4. quiet: there are words on its lower end */
static void ground(int clear, int quiet)
{
	int low = band(0), high = band(1);
	for (int y = g_y0 > HORIZON ? g_y0 : HORIZON + 1; y < g_y1; y++) {
		uint16_t *p = g_line(y);
		int d = y - HORIZON, wide = FAR * 64 + (CLOSE - FAR) * 64 * d / (LCD_H - HORIZON), far = 65 * 64000 / wide; /* of a megahertz; to the edge in kHz */
		int dim = d < 26 ? 6 + d * 10 / 26 : 16, from = stand - far > low ? stand - far : low, to = stand + far < high ? stand + far : high;
		if (quiet && y > 130)
			dim = y > 142 ? 4 : 4 + 142 - y;
		if (d == 3 || d == 9 || d == 19 || d == 36)
			for (int i = 0; i < LCD_W; i++)
				mix(&p[i], T->accent, (2 + d / 11) * dim >> 4);
		for (int q = (from + 499) / 500 * 500; q <= to; q += 500) {
			int off = q - stand, x = 64 * 64 + off * wide / 1000;
			crosses(p, x, x + off * 66 / 1000, T->accent, (q % 1000 ? 5 : 11) * dim >> 4);
		}
		for (int i = -6; i < 6; i++) { /* the light around the beam */
			int k = i < 0 ? 6 + i : 5 - i;
			mix(&p[64 + i], T->accent, k * (2 + 2 * clear) * dim >> 6);
		}
		crosses(p, 64 * 64 - d / 2, 64 * 64 + d / 2, T->text, (4 + 3 * clear) * dim >> 4);
	}
}

static void post(int khz, int strong)
{
	int x = 64 * 64 + (khz - stand) * FAR * 64 / 1000, high = 1 + 5 * strong / 2, near = __builtin_abs(khz - stand);
	if (near < 300 || near > 6200)
		return;
	for (int y = g_y0 > HORIZON - high - 4 ? g_y0 : HORIZON - high - 4; y <= HORIZON && y < g_y1; y++) {
		uint16_t *p = g_line(y);
		for (int i = (x >> 6) - 4; i < (x >> 6) + 5; i++) {
			int dx = i * 64 + 32 - x, dy = (HORIZON - high - y) * 64, top = dy > -300 ? root(dx * dx + dy * dy) : 300, d = dy > 0 ? top : __builtin_abs(dx);
			if (i < 0 || i >= LCD_W)
				continue;
			mix(&p[i], T->accent, (d < 76 ? (76 - d) / 6 : 0) + (d < 240 ? (240 - d) / 50 : 0));
			mix(&p[i], T->accent, top < 280 ? (280 - top) / 24 : 0);
			mix(&p[i], T->text, top < 128 ? (128 - top) / 4 < 16 ? (128 - top) / 4 : 16 : 0);
		}
	}
}

static void horizon(uint16_t c)
{
	for (int x = 0; x < LCD_W; x++) {
		int a = wave[x], b = wave[x + 1], up = a > b ? a : b, down = a > b ? b : a, y = HORIZON - (up >> 3) - 4, end = HORIZON - (down >> 3) + 5;
		if (y < g_y0)
			y = g_y0;
		if (end > g_y1)
			end = g_y1;
		for (uint16_t *p = g_line(y); y < end; y++, p += LCD_W) {
			int at = (HORIZON - y) * 8, d = at > up ? at - up : at < down ? down - at : 0;
			if (d > 30)
				continue;
			mix(&p[x], T->accent, (36 - d) / 5);
			if (d < 10)
				mix(&p[x], c, d < 3 ? 16 : (10 - d) * 2);
		}
	}
}

/* The sound of this moment: n pairs of samples, or 0. 1 = that is another picture */
static int hear(const int16_t *s, int n)
{
	int most = 0, from = 0, moved = 0;
	for (int i = 0; s && i < 2 * n; i += 8)
		most = __builtin_abs(s[i]) > most ? __builtin_abs(s[i]) : most;
	peak = most > peak - peak / 32 ? most : peak - peak / 32;
	if (s) /* it rises through the middle, so that a tone stands still */
		for (from = 0; from < n - 4 * LCD_W - 8 && !(s[2 * (from + 256)] < 0 && s[2 * (from + 260)] >= 0); from++)
			;
	for (int x = 0; x <= LCD_W; x++) {
		int off = (x - 64) * (x - 64), room = 5 + HIGH_UP * 8 * 64 / (64 + off / 9 + off * off / 6500), is = 0;
		if (s)
			is = (s[2 * (from + 4 * x)] + s[2 * (from + 4 * x) + 2]) * room / (2 * (peak > 1500 ? peak : 1500));
		is = (wave[x] + 3 * (is > room ? room : is < -room ? -room : is)) / 4;
		moved |= is != wave[x];
		wave[x] = (int8_t)is;
	}
	return moved;
}

static void number(const char *s, uint16_t c, int shine)
{
	int u = 116, all = *s == '1' ? 0 : -13;
	for (const char *p = s; *p > ' '; p++)
		all += 2 + ADVANCE(*p);
	for (int x = 64 * 16 - (all * u >> 5); *s > ' '; x += u * (2 + ADVANCE(*s)) >> 4, s++)
		sign(*s == '.' ? POINT : *s - '0', x, 25 * 16, u, 21, c, shine);
}

void dial_scene(int quiet)
{
	char b[16];
	int on = !air_paused && radio_khz && !radio_nothing && radio_state != RADIO_SEARCHING && radio_state != RADIO_FAILED;
	uint16_t c = on ? T->text : T->accent;
	if (!stand)
		stand = shown = goal();
	paper = on_paper();
	ground(on ? radio_bars : 0, quiet);
	for (const struct station *s = stations; s < stations + nstations; s++)
		if ((int)STATION_KHZ(s) >= band(0) && (int)STATION_KHZ(s) <= band(1))
			post((int)STATION_KHZ(s), s->at >> 11 & 7);
	horizon(c);
	number(khz_str(b, (uint32_t)shown), c, on ? 5 : 2);
}

void dial_tick(uint32_t now, int other)
{
	static uint32_t then, since;
	static int piece = -1;
	int n = 0, off = goal() - stand;
	const int16_t *s = air_paused ? 0 : radio_piece(&n, &piece);
	if (shown != goal() && (other || now - since >= 80)) {
		since = now;
		shown = goal();
		if (!other)
			app_draw(HDR_H, 40);
	}
	if (!s && now - then < 40 && !other)
		return;
	then = now;
	stand = off * off < 1600 ? goal() : stand + off * 3 / 8;
	other |= off;
	if (hear(s, n) || other)
		app_draw(other ? DIAL_Y : HORIZON - HIGH_UP - 4, other ? LCD_H - DIAL_Y : 2 * HIGH_UP + 10);
}
