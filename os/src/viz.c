#include "viz.h"
#include "gfx.h"
#include "ui.h"
#include "player.h"

#define CY 73 /* the moon and the wave line of the wallpaper */
#define WY 82
#define MOON 26.0f
#define ORBIT 54.0f

static float len[NBANDS], peak[NBANDS], pulse, prog, shock, bass_avg;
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
	paper = (T->bg >> 5 & 63) > (T->text >> 5 & 63);
	for (int i = 0; i <= 32; i++)
		ramp[i] = spread(i <= 16 ? g_mix(0, T->accent, i) : i <= 24 ? g_mix(T->accent, T->glow, (i - 16) * 2) : g_mix(T->glow, T->text, (i - 24) * 2));
	for (int i = 0; i < NBANDS; i++) {
		len[i] = (float)bar[i] * (24.0f / 255);
		peak[i] = len[i] > peak[i] ? len[i] : peak[i] - .35f;
	}
	float bass = (float)(bar[1] + bar[2] + bar[3] + bar[4]) * (1.0f / 1020);
	if (!calm && bass > bass_avg + .10f && bass > .35f && (shock <= 0 || shock > 14))
		shock = 2; /* a beat sends a ring outwards */
	else if (shock > 0)
		shock = shock > 26 ? 0 : shock + 2.6f;
	bass_avg += (bass - bass_avg) * .2f;
	pulse = calm ? 8 : 7 + bass * 24;
	prog = (float)progress * (1.0f / 256);
	for (int i = 0; i < LCD_W / 2; i++)
		wave[i] = calm ? 0 : live[i] > wave[i] ? live[i] : (uint8_t)((wave[i] * 3 + live[i]) / 4);
}

static inline void add(uint16_t *p, int k)
{
	if (paper) {
		*p = g_mix(*p, T->accent, k > 32 ? 16 : k / 2);
		return;
	}
	uint32_t v = spread(*p) + ramp[k > 32 ? 32 : k];
	uint32_t over = v & 0x08010020; /* a channel that ran over becomes full */
	if (over & 0x20) v |= 0x1f;
	if (over & 0x10000) v |= 0xf800;
	if (over & 0x08000000) v |= 0x07e00000;
	v &= 0x07e0f81f;
	*p = (uint16_t)(v | v >> 16);
}

void viz_row(int y, uint16_t *p)
{
	float dy = (float)(y - CY);
	for (int i = 0; i < 58; i++) {
		float dx = (float)i + .5f, r2 = dx * dx + dy * dy;
		if (r2 > 57 * 57)
			break;
		if (r2 < 20 * 20)
			continue;
		float r = g_root(r2), d = r - MOON, g = pulse / (1 + d * d * .35f), l, turn;
		/* angle from straight down (0) to straight up (1), good to half a degree */
		float ay = dy < 0 ? -dy : dy, t = dx < ay ? dx / ay : ay / dx;
		t = t * (.3183f * .9724f - .3183f * .1919f * t * t);
		t = dx < ay ? t : .5f - t;
		turn = dy < 0 ? 1 - t : t;
		if (d > 2) { /* rays: deep notes at the bottom, high ones at the top */
			float f = turn * NBANDS;
			int b = (int)f;
			b = b > NBANDS - 1 ? NBANDS - 1 : b;
			f = f - (float)b - .5f;
			f = (f < 0 ? -f : f) * (3.1416f / NBANDS) * r;
			float in = .037f * r + .5f - f, along = d - 2, tip = along - peak[b] - 1.5f;
			if (in > 0 && along < len[b] + 1) {
				in = in > 1 ? 1 : in;
				if (along > len[b])
					in *= len[b] + 1 - along;
				g += in * (8 + 20 * along / (len[b] + 1));
			}
			if (in > 0 && tip > -1 && tip < 1 && peak[b] > 1.5f) /* the spark above each ray */
				g += (in > 1 ? 1 : in) * (tip < 0 ? 1 + tip : 1 - tip) * 24;
			if (shock > 0) {
				float w = d - shock;
				w = w < 0 ? -w : w;
				if (w < 2)
					g += (2 - w) * (28 - shock) * .28f;
			}
		}
		int right = (int)g, left = right;
		d = r - ORBIT;
		d = d < 0 ? -d : d;
		if (d < 3) { /* orbit: clockwise from the top; the played part glows, the planet is now */
			float a[2] = { (1 - turn) * .5f, (1 + turn) * .5f };
			for (int s = 0; s < 2; s++) {
				float at = (a[s] - prog) * 339.0f;
				at = at > 170 ? at - 339 : at < -170 ? at + 339 : at; /* at the top the orbit begins and ends */
				float q = g_root(at * at + d * d);
				l = d < 1 ? (1 - d) * (a[s] < prog ? 20 : 7) : 0;
				if (q < 3)
					l = q < 2 ? 32 : (3 - q) * 32;
				if (s)
					left += (int)l;
				else
					right += (int)l;
			}
		}
		if (right > 0)
			add(&p[LCD_W / 2 + i], right);
		if (left > 0)
			add(&p[LCD_W / 2 - 1 - i], left);
	}
	int a = y > WY ? y - WY : WY - y;
	if (a <= 22)
		for (int x = 0; x < LCD_W; x++)
			if (a <= wave[x / 2] && (x & 1 || a == 0))
				add(&p[x], 26 - 16 * a / (wave[x / 2] + 1));
}
