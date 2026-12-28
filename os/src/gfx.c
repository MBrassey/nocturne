#include "gfx.h"
#ifdef SIM
static uint16_t strip[STRIP_H * LCD_W];
#else
static uint16_t strip[STRIP_H * LCD_W] __attribute__((section(".lowbss"), aligned(4)));
#endif
static int sy, sh, cx0, cx1 = LCD_W;

uint16_t g_mix(uint16_t a, uint16_t b, int k)
{
	uint32_t x = (a | (uint32_t)a << 16) & 0x07e0f81f, y = (b | (uint32_t)b << 16) & 0x07e0f81f;
	uint32_t r = ((x * (uint32_t)(16 - k) + y * (uint32_t)k) >> 4) & 0x07e0f81f;
	return (uint16_t)(r | r >> 16);
}

void gfx_open(int y, int h)
{
	sy = y;
	sh = h > STRIP_H ? STRIP_H : h;
	cx0 = 0;
	cx1 = LCD_W;
}

void gfx_close(void)
{
	lcd_blit(0, sy, LCD_W, sh, strip);
}

void gfx_paint(void (*scene)(void), int y, int h)
{
	int end = y + h > LCD_H ? LCD_H : y + h;
	for (y = y < 0 ? 0 : y; y < end; y += STRIP_H) {
		gfx_open(y, end - y);
		scene();
		gfx_close();
	}
}

int g_alpha = 16;
uint16_t *g_line(int y) { return y >= sy && y < sy + sh ? &strip[(y - sy) * LCD_W] : 0; }

void g_clipx(int x0, int x1) { cx0 = x0 < 0 ? 0 : x0; cx1 = x1 > LCD_W ? LCD_W : x1; }

static inline void blend(int x, int y, uint16_t c, int a)
{
	if (a <= 0 || x < cx0 || x >= cx1 || y < sy || y >= sy + sh)
		return;
	uint16_t *p = &strip[(y - sy) * LCD_W + x];
	*p = a >= 15 ? c : g_mix(*p, c, a);
}

void g_grad(uint16_t t, uint16_t b)
{
	static const uint8_t bayer[4][4] = { { 0, 8, 2, 10 }, { 12, 4, 14, 6 }, { 3, 11, 1, 9 }, { 15, 7, 13, 5 } };
	for (int y = 0; y < sh; y++) {
		int f = (y + sy) * 256 / LCD_H; /* 8.8 position; each channel dithered on its own step size */
		int ch[3][2] = { { t >> 11, b >> 11 }, { t >> 5 & 63, b >> 5 & 63 }, { t & 31, b & 31 } };
		uint16_t row[4];
		for (int x = 0; x < 4; x++) {
			int d = bayer[(y + sy) & 3][x] * 16, v[3];
			for (int i = 0; i < 3; i++)
				v[i] = (ch[i][0] * 256 + (ch[i][1] - ch[i][0]) * f + d) >> 8;
			row[x] = (uint16_t)(v[0] << 11 | v[1] << 5 | v[2]);
		}
		for (int x = 0; x < LCD_W; x++)
			strip[y * LCD_W + x] = row[x & 3];
	}
}

void g_rect(int x, int y, int w, int h, uint16_t c)
{
	int x1 = x + w > cx1 ? cx1 : x + w, y1 = y + h > sy + sh ? sy + sh : y + h;
	if (x < cx0) x = cx0;
	if (y < sy) y = sy;
	for (; y < y1; y++)
		for (int i = x; i < x1; i++) {
			uint16_t *p = &strip[(y - sy) * LCD_W + i];
			*p = g_alpha >= 16 ? c : g_mix(*p, c, g_alpha);
		}
}

/* 0..16 coverage of pixel (dx,dy) from a corner circle of radius r (4x4 supersampling) */
static int corner(int r, int dx, int dy)
{
	int n = 0, R = r * 8;
	for (int j = 1; j < 8; j += 2)
		for (int i = 1; i < 8; i += 2) {
			int ax = R - (dx * 8 + i), ay = R - (dy * 8 + j);
			n += ax * ax + ay * ay <= R * R;
		}
	return n;
}

void g_rrect(int x, int y, int w, int h, int r, uint16_t c)
{
	if (y >= sy + sh || y + h <= sy || w <= 0 || h <= 0)
		return;
	if (r * 2 > h) r = h / 2;
	if (r * 2 > w) r = w / 2;
	g_rect(x, y + r, w, h - 2 * r, c);
	for (int j = 0; j < r; j++) {
		int a = y + j, b = y + h - 1 - j;
		if ((a < sy || a >= sy + sh) && (b < sy || b >= sy + sh))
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

static void alpha(const uint8_t *bits, int x, int y, int w, int h, uint16_t c)
{
	if (y >= sy + sh || y + h <= sy || x >= cx1 || x + w <= cx0)
		return;
	for (int j = 0; j < h; j++) {
		if (y + j < sy || y + j >= sy + sh)
			continue;
		for (int i = 0; i < w; i++) {
			int n = j * w + i;
			blend(x + i, y + j, c, n & 1 ? bits[n >> 1] >> 4 : bits[n >> 1] & 15);
		}
	}
}

void g_icon(const struct icon *i, int x, int y, uint16_t c) { alpha(i->bits, x, y, i->w, i->h, c); }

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

/* Latin-1 where the font has it, common typography folded to ASCII, otherwise '?' */
static const struct glyph *glyph(const struct font *f, uint32_t c)
{
	static const char base[] = "AAAAAAACEEEEIIIIDNOOOOOxOUUUUYPsaaaaaaaceeeeiiiidnooooo/ouuuuypy";
	if (c == 0x2018 || c == 0x2019) c = '\'';
	if (c == 0x201c || c == 0x201d) c = '"';
	if (c == 0x2013 || c == 0x2014) c = '-';
	if (c >= 0xa0 && c < 0x100) {
		if (f->n > 95)
			return &f->gl[95 + c - 0xa0];
		c = c >= 0xc0 ? (uint8_t)base[c - 0xc0] : ' ';
	}
	return &f->gl[c >= 32 && c < 127 ? c - 32 : '?' - 32];
}

int g_text(const struct font *f, int x, int y, const char *s, uint16_t c)
{
	if (y >= sy + sh || y + f->height + 3 <= sy)
		return x;
	while (*s && x < cx1) {
		const struct glyph *g = glyph(f, next_cp(&s));
		alpha(f->bits + g->off, x + g->xo, y + g->yo, g->w, g->h, c);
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
