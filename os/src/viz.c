#include "viz.h"
#include "gfx.h"
#include "ui.h"
#include "app.h"
#include "player.h"
#include "settings.h"

#define CY 73 /* the core, and below it the wave */
#define WY 82
#define CORE 26.0f
#define ORBIT 54.0f

float viz_prog;
static float len[NBANDS], peak[NBANDS], pulse;
static int shock, bass_avg; /* how far the ring of a beat has come, in fifths of a pixel, or 0; the usual bass, 16 times */
static uint8_t wave[LCD_W / 2], live[LCD_W / 2];
static uint32_t ramp[33]; /* light from none to white, channels spread out for adding */
static int paper; /* dark on light: colours the page, as light would not show */

static uint32_t spread(uint16_t c) { return (c | (uint32_t)c << 16) & 0x07e0f81f; }

/* loudest sample of each of 64 slices; every other one is looked at */
void viz_wave(const int16_t *s, int frames)
{
	int step = frames / LCD_W * 2;
	for (int i = 0; i < LCD_W / 2 && !s; i++)
		live[i] = 0;
	for (int i = 0; i < LCD_W / 2 && step; i++) {
		int m = 0;
		for (int k = 0; k < step; k += 2, s += 4) {
			int v = s[0] + s[1];
			v = v < 0 ? -v : v;
			m = v > m ? v : m;
		}
		int edge = i < LCD_W / 4 ? i : LCD_W / 2 - 1 - i; /* tallest in the middle, like the artwork */
		m = m * (edge + 8) / 52000;
		live[i] = (uint8_t)(m > 22 ? 22 : m);
	}
}

void viz_frame(const int *bar, int progress, int calm)
{
	paper = on_paper();
	for (int i = 0; i <= 32; i++)
		ramp[i] = spread(i <= 16 ? g_mix(0, T->accent, i) : i <= 24 ? g_mix(T->accent, T->glow, (i - 16) * 2) : g_mix(T->glow, T->text, (i - 24) * 2));
	for (int i = 0; i < NBANDS; i++) {
		len[i] = (float)bar[i] * (24.0f / 255);
		peak[i] = len[i] > peak[i] ? len[i] : peak[i] - .35f;
	}
	int bass = bar[1] + bar[2] + bar[3] + bar[4]; /* up to 1020 */
	if (!calm && 16 * bass > bass_avg + 1632 && bass > 357 && (!shock || shock > 70))
		shock = 10; /* a beat sends a ring outwards */
	else if (shock)
		shock = shock > 130 ? 0 : shock + 13;
	bass_avg += (16 * bass - bass_avg) / 5;
	pulse = calm ? 8 : 7 + (float)bass * (24.0f / 1020);
	viz_prog = (float)progress * (1.0f / 256);
	for (int i = 0; i < LCD_W / 2; i++)
		wave[i] = calm ? 0 : live[i] > wave[i] ? live[i] : (uint8_t)((wave[i] * 3 + live[i]) / 4);
}

static __attribute__((noinline)) void add(uint16_t *p, int k)
{
	if (paper) {
		*p = g_mix(*p, T->accent, k > 32 ? 16 : k / 2);
		return;
	}
	uint32_t v = spread(*p) + ramp[k > 32 ? 32 : k];
	uint32_t over = v & 0x08010020; /* a channel that ran over becomes full */
	if (over)
		v |= (over - (over >> 6)) | (over - (over >> 5));
	v &= 0x07e0f81f;
	*p = (uint16_t)(v | v >> 16);
}

#define PART static inline __attribute__((always_inline)) /* of viz_row(), which works for every pixel: on its own each would need more time and room */
struct light { int left, right; }; /* for a pixel of the right half, and for its twin in the left one */

/* Where it lies round the core, from straight down (0) to straight up (1), good to half a degree; it reaches neither */
PART float turn_of(float dx, float dy)
{
	float ay = __builtin_fabsf(dy), t = dx < ay ? dx / ay : ay / dx;
	t = t * (.3183f * .9724f - .3183f * .1919f * t * t);
	t = dx < ay ? t : .5f - t;
	return dy < 0 ? 1 - t : t;
}

/* Rays: deep notes at the bottom, high ones at the top, and a spark above each. d: how far from the core; g: its light so far. While the volume
 * is being changed they are shorter: that makes room for the 30 steps of its scale, in line with them from the lower left to the lower right */
PART float rays(float g, float r, float d, float turn, int loud, struct light *to)
{
	float f = turn * NBANDS;
	int b = (int)f;
	f = f - (float)b - .5f;
	f = __builtin_fabsf(f) * (3.1416f / NBANDS) * r;
	float in = .037f * r + .5f - f, along = d - 2;
	if (!(in > 0))
		return g;
	in = in > 1 ? 1 : in;
	if (loud) {
		along *= 1.55f;
		if (b > 8 && (unsigned)((int)d - 20) < 5) {
			int k = (int)(in * 26);
			to->left = b - 8 < loud ? k : k / 4;
			to->right = 39 - b < loud ? k : 39 - b > limits[set.limit] ? 0 : k / 4;
		}
	}
	float spark = 1 - __builtin_fabsf(along - peak[b] - 1.5f);
	if (along < len[b] + 1) {
		if (along > len[b])
			in *= len[b] + 1 - along;
		g += in * (8 + 20 * along / (len[b] + 1));
	}
	if (spark > 0 && peak[b] > 1.5f)
		g += in * spark * 24;
	return g;
}

/* Clockwise from the top: what has been played glows, and the planet is now */
PART void orbit(float r, float turn, struct light *to)
{
	float d = __builtin_fabsf(r - ORBIT);
	if (!(d < 3))
		return;
	float a[2] = { (1 - turn) * .5f, (1 + turn) * .5f };
	for (int s = 0; s < 2; s++) {
		float at = __builtin_fabsf(a[s] - viz_prog) * 339.0f;
		if (at > 170) /* at the top it begins and ends */
			at -= 339;
		float q = g_root(at * at + d * d), l = d < 1 ? (1 - d) * (a[s] < viz_prog ? 20 : 7) : 0;
		if (q < 3)
			l = q < 2 ? 32 : (3 - q) * 32;
		if (s)
			to->left += (int)l;
		else
			to->right += (int)l;
	}
}

/* Above and below its middle it has every other column. The core is empty for the number while the volume stands there: shell/nowplaying.c */
PART void wave_row(int y, uint16_t *p, int loud)
{
	int a = y > WY ? y - WY : WY - y;
	if (a <= 22)
		for (int x = a > 0; x < LCD_W; x += 1 + (a > 0))
			if (a <= wave[x / 2] && !(loud && (unsigned)(x - 38) < 52))
				add(&p[x], 26 - 16 * a / (wave[x / 2] + 1));
}

void viz_row(int y, uint16_t *p)
{
	float dy = (float)(y - CY);
	float dx = .5f, r2 = 20 * 20 - dy * dy, beat = (float)shock * .2f;
	int loud = vol_on; /* 1 + the volume, which stands in the picture while it is being changed, or 0 */
	if (r2 > 0) /* within the core there is nothing */
		dx += (float)(int)(g_root(r2) + .4f);
	for (; (r2 = dx * dx + dy * dy) <= 57 * 57; dx++) {
		if (r2 < 20 * 20)
			continue;
		int i = (int)dx;
		float r = g_root(r2), d = r - CORE, g = pulse / (1 + d * d * .35f), turn = 0;
		struct light is = { 0, 0 };
		if (d > 2) {
			turn = turn_of(dx, dy);
			g = rays(g, r, d, turn, loud, &is);
			if (shock) {
				float w = __builtin_fabsf(d - beat);
				if (w < 2)
					g += (2 - w) * (28 - beat) * .28f;
			}
		}
		is.right += (int)g;
		is.left += (int)g;
		orbit(r, turn, &is);
		if (is.right > 0)
			add(&p[LCD_W / 2 + i], is.right);
		if (is.left > 0)
			add(&p[LCD_W / 2 - 1 - i], is.left);
	}
	wave_row(y, p, loud);
}
