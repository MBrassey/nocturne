#include <string.h>
#include "gfx.h"
#include "player.h"
uint16_t strip[STRIP_H * LCD_W] LOWBSS;
static int sh, cx0, cx1 = LCD_W, fade_l, fade_r;
int g_x0, g_x1 = LCD_W, g_y0, g_y1, g_alpha = 16, g_floor;

uint16_t g_mix(uint16_t a, uint16_t b, int k)
{
	uint32_t x = (a | (uint32_t)a << 16) & 0x07e0f81f, y = (b | (uint32_t)b << 16) & 0x07e0f81f;
	uint32_t r = ((x * (uint32_t)(16 - k) + y * (uint32_t)k) >> 4) & 0x07e0f81f;
	return (uint16_t)(r | r >> 16);
}

static void pack(uint16_t *d, const uint16_t *s, int w)
{
	if (!(((uintptr_t)d | (uintptr_t)s) & 3))
		for (; w > 1; w -= 2, d += 2, s += 2)
			*(uint32_t *)(void *)d = *(const uint32_t *)(const void *)s;
	while (w-- > 0)
		*d++ = *s++;
}

void gfx_box(void (*scene)(void), int x, int y, int w, int h)
{
	int end = y + h > LCD_H ? LCD_H : y + h;
	g_x0 = x < 0 ? 0 : x;
	g_x1 = x + w > LCD_W ? LCD_W : x + w;
	w = g_x1 - g_x0;
	if (w <= 0)
		return;
	for (y = y < 0 ? 0 : y; y < end; y += STRIP_H) {
		sh = end - y > STRIP_H ? STRIP_H : end - y;
		g_y0 = y;
		g_y1 = y + sh;
		g_clipx(0, LCD_W);
		scene();
		if (w < LCD_W) /* the panel wants the rectangle in one piece */
			for (int j = 0; j < sh; j++)
				pack(&strip[j * w], &strip[j * LCD_W + g_x0], w);
		player_fill();
		lcd_blit(g_x0, g_y0, w, sh, strip);
	}
}

void gfx_paint(void (*scene)(void), int y, int h) { gfx_box(scene, 0, y, LCD_W, h); }

uint16_t *g_line(int y) { return y >= g_y0 && y < g_y1 ? &strip[(y - g_y0) * LCD_W] : 0; }
int g_hit(int y, int h) { return y < g_y1 && y + h > g_y0; }

void g_clipx(int x0, int x1)
{
	cx0 = x0 < g_x0 ? g_x0 : x0;
	cx1 = x1 > g_x1 ? g_x1 : x1;
	fade_l = fade_r = -99;
}

#define FADE 8
void g_fade(int left, int right)
{
	fade_l = left;
	fade_r = right;
}

static inline void blend(int x, int y, uint16_t c, int a)
{
	if (a <= 0 || x < cx0 || x >= cx1 || y < g_y0 || y >= g_y1)
		return;
	uint16_t *p = &strip[(y - g_y0) * LCD_W + x];
	*p = a >= 15 ? c : g_mix(*p, c, a);
}

void g_grad(uint16_t t, uint16_t b)
{
	static const uint8_t bayer[4][4] = { { 0, 8, 2, 10 }, { 12, 4, 14, 6 }, { 3, 11, 1, 9 }, { 15, 7, 13, 5 } };
	for (int y = 0; y < sh; y++) {
		int f = (y + g_y0) * 256 / LCD_H; /* 8.8 position; each channel dithered on its own step size */
		int ch[3][2] = { { t >> 11, b >> 11 }, { t >> 5 & 63, b >> 5 & 63 }, { t & 31, b & 31 } };
		uint16_t row[4];
		for (int x = 0; x < 4; x++) {
			int d = bayer[(y + g_y0) & 3][x] * 16, v[3];
			for (int i = 0; i < 3; i++)
				v[i] = (ch[i][0] * 256 + (ch[i][1] - ch[i][0]) * f + d) >> 8;
			row[x] = (uint16_t)(v[0] << 11 | v[1] << 5 | v[2]);
		}
		for (int x = g_x0; x < g_x1; x++)
			strip[y * LCD_W + x] = row[x & 3];
	}
}

void g_rect(int x, int y, int w, int h, uint16_t c)
{
	int x1 = x + w > cx1 ? cx1 : x + w, y1 = y + h > g_y1 ? g_y1 : y + h;
	if (x < cx0) x = cx0;
	if (y < g_y0) y = g_y0;
	for (; y < y1; y++)
		for (int i = x; i < x1; i++) {
			uint16_t *p = &strip[(y - g_y0) * LCD_W + i];
			*p = g_alpha >= 16 ? c : g_mix(*p, c, g_alpha);
		}
}

/* 0..16 coverage of pixel (dx,dy) from a corner circle of radius r */
static int corner(int r, int dx, int dy)
{
	float x = (float)(r - dx) - .5f, y = (float)(r - dy) - .5f;
	int k = (int)(((float)r + .5f - g_root(x * x + y * y)) * 16);
	return k < 0 ? 0 : k > 16 ? 16 : k;
}

void g_rrect(int x, int y, int w, int h, int r, uint16_t c)
{
	if (y >= g_y1 || y + h <= g_y0 || w <= 0 || h <= 0)
		return;
	if (r * 2 > h) r = h / 2;
	if (r * 2 > w) r = w / 2;
	g_rect(x, y + r, w, h - 2 * r, c);
	for (int j = 0; j < r; j++) {
		int a = y + j, b = y + h - 1 - j;
		if ((a < g_y0 || a >= g_y1) && (b < g_y0 || b >= g_y1))
			continue;
		g_rect(x + r, a, w - 2 * r, 1, c);
		g_rect(x + r, b, w - 2 * r, 1, c);
		for (int i = 0; i < r; i++) {
			int k = corner(r, i, j) * g_alpha / 16;
			blend(x + i, a, c, k);
			blend(x + w - 1 - i, a, c, k);
			blend(x + i, b, c, k);
			blend(x + w - 1 - i, b, c, k);
		}
	}
}

/* Pictures are packed (tools/mkassets.py): the code for a value depends on the ones to its left and above
 * it. unpack[surroundings][next 7 bits] = length << 4 | value. */
static uint8_t unpack[9][128];

void gfx_init(void)
{
	for (int s = 0; s < 9; s++) {
		uint8_t *u = unpack[s];
		for (int n = 1; n < 8; n++)
			for (int v = 0; v < 16; v++)
				if ((art_len[s][v >> 1] >> (v & 1) * 4 & 15) == n)
					for (int k = 128 >> n; k--;)
						*u++ = (uint8_t)(n << 4 | v);
	}
}

__attribute__((optimize("O2"))) static void alpha(uint32_t at, int x, int y, int w, int h, uint16_t c)
{
	uint8_t above[64] = { 0 };
	int i0 = x < cx0 ? cx0 - x : 0, i1 = x + w > cx1 ? cx1 - x : w;
	int j1 = y + h > g_y1 ? g_y1 - y : h;
	int soft = x < fade_l + FADE || (fade_r > 0 && x + w > fade_r - FADE);
	if (y + h <= g_y0 || i0 >= i1)
		return;
	at *= 8;
	for (int j = 0; j < j1; j++) {
		uint16_t *p = y + j >= g_y0 ? &strip[(y + j - g_y0) * LCD_W] : 0;
		int from = p ? i0 : w, left = 0;
		for (int i = 0; i < w; i++) {
			uint32_t next;
			__builtin_memcpy(&next, &art_bits[at >> 3], 4);
			int e = unpack[left * 3 + above[i]][__builtin_bswap32(next) << (at & 7) >> 25], a = e & 15;
			at += (uint32_t)e >> 4;
			left = a ? a < 15 ? 1 : 2 : 0;
			above[i] = (uint8_t)left;
			if (a <= g_floor || i < from || i >= i1)
				continue;
			if (soft) {
				int l = x + i - fade_l, r = fade_r > 0 ? fade_r - 1 - x - i : FADE;
				l = l < r ? l : r;
				if (l < FADE)
					a = l < 0 ? 0 : a * (2 * l + 1) / (2 * FADE);
			}
			p[x + i] = a >= 15 ? c : g_mix(p[x + i], c, a);
		}
	}
}

void g_icon(const struct icon *i, int x, int y, uint16_t c) { alpha(i->off, x, y, i->w, i->h, c); }

static uint32_t next_cp(const char **s)
{
	const uint8_t *p = (const uint8_t *)*s;
	uint32_t c = *p++;
	int n = c >= 0xf0 ? 3 : c >= 0xe0 ? 2 : c >= 0xc0 ? 1 : 0;
	if (n)
		c &= 0x3fu >> n;
	for (; n && (*p & 0xc0) == 0x80; n--)
		c = c << 6 | (*p++ & 0x3f);
	*s = (const char *)p;
	return c;
}

/* Latin-1 where the font has it, other Latin letters without their accent, common typography folded
 * to ASCII, otherwise '?'. Separate accents (as written by some computers) are left out. */
static const struct glyph *glyph(const struct font *f, uint32_t c)
{
	static const char base[] = "AAAAAAACEEEEIIIIDNOOOOOxOUUUUYPsaaaaaaaceeeeiiiidnooooo/ouuuuypy"
		"AaAaAaCcCcCcCcDdDdEeEeEeEeEeGgGgGgGgHhHhIiIiIiIiIiIiJjKkkLlLlLlL"
		"lLlNnNnNnnNnOoOoOoOoRrRrRrSsSsSsSsTtTtTtUuUuUuUuUuUuWwYyYZzZzZzs";
	static const struct glyph none;
	if ((c >= 0x300 && c < 0x370) || (c >= 0x200b && c < 0x2010) || c == 0xfeff || c == 0xfe0f)
		return &none;
	if (c == 0x2026)
		return &f->gl[f->n - 1];
	if (c >= 0x2010 && c <= 0x2015) c = '-';
	if (c >= 0x2018 && c <= 0x201b) c = '\'';
	if (c >= 0x201c && c <= 0x201f) c = '"';
	if (c > 0xff00 && c < 0xff5f) c -= 0xfee0;
	if (c == 0x3000) c = ' ';
	if (c >= 0xa0 && c < 0x100 && f->n > 96)
		return &f->gl[95 + c - 0xa0];
	if (c >= 0xa0 && c < 0x180)
		c = c >= 0xc0 ? (uint8_t)base[c - 0xc0] : ' ';
	return &f->gl[c >= 32 && c < 127 ? c - 32 : '?' - 32];
}

int g_text(const struct font *f, int x, int y, const char *s, uint16_t c)
{
	if (!g_hit(y, f->height + 3))
		return x;
	while (*s && x < cx1) {
		const struct glyph *g = glyph(f, next_cp(&s));
		alpha(f->base + g->off, x + g->xo, y + g->yo, g->w, g->h, c);
		x += g->adv;
	}
	return x;
}

int g_width(const struct font *f, const char *s)
{
	int w = 0;
	while (*s)
		w += glyph(f, next_cp(&s))->adv;
	return w;
}
