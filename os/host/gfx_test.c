/* Host test: every glyph and icon, drawn through the real unpacking code, equals its unpacked original. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "gfx.h"
#include "assets_raw.h"
static uint16_t got[LCD_H][LCD_W];
void lcd_blit(int x, int y, int w, int h, const uint16_t *p)
{
	for (int j = 0; j < h; j++)
		memcpy(&got[y + j][x], p + j * w, (size_t)w * 2);
}
void player_fill(void) {}
static unsigned at;
static int X, Y;
static void scene(void)
{
	g_rect(0, 0, LCD_W, LCD_H, 0);
	if (raw[at].f) {
		const struct glyph *g = &raw[at].f->gl[raw[at].n];
		struct icon i = { (uint16_t)(raw[at].f->base + g->off), (uint8_t)g->w, (uint8_t)g->h };
		g_icon(&i, X, Y, 0xffff);
	} else {
		g_icon(raw[at].i, X, Y, 0xffff);
	}
}

int main(void)
{
	static const int where[][2] = { { 0, 0 }, { 40, 13 }, { -5, 31 }, { 120, 70 }, { 60, -4 }, { 50, 152 } }; /* cut by strips and edges */
	unsigned long px = 0;
	gfx_init();
	for (at = 0; at < sizeof(raw) / sizeof(raw[0]); at++) {
		int w = raw[at].f ? raw[at].f->gl[raw[at].n].w : raw[at].i->w, h = raw[at].f ? raw[at].f->gl[raw[at].n].h : raw[at].i->h;
		if (strlen(raw[at].px) != (size_t)(w * h))
			return printf("picture %u: wrong size\n", at), 1;
		for (unsigned k = 0; k < sizeof(where) / sizeof(where[0]); k++) {
			X = where[k][0];
			Y = where[k][1];
			gfx_paint(scene, 0, LCD_H);
			for (int y = 0; y < LCD_H; y++)
				for (int x = 0; x < LCD_W; x++, px++) {
					int in = x >= X && x < X + w && y >= Y && y < Y + h;
					char d[2] = { in ? raw[at].px[(y - Y) * w + x - X] : '0', 0 };
					int a = (int)strtol(d, 0, 16);
					if (got[y][x] != (a == 15 ? 0xffff : g_mix(0, 0xffff, a)))
						return printf("picture %u: wrong at %d,%d\n", at, x - X, y - Y), 1;
				}
		}
	}
	printf("gfx_test: %u pictures, %lu pixels, all equal\n", at, px);
	return 0;
}
