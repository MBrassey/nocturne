#include <string.h>
#include "gfx.h"
#include "player.h"
uint16_t strip[STRIP_H * LCD_W] LOWBSS;
static int sx0, sx1, sy, sh; /* the strip: its columns, its first row, how many */
static int fade_l, fade_r;
int g_x0, g_x1 = LCD_W, g_y0, g_y1, g_left, g_right = LCD_W, g_alpha = 16, g_floor;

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

void g_strip(int x0, int x1, int y, int h)
{
	sx0 = x0;
	sx1 = x1;
	sy = y;
	sh = h;
	g_only(0, 0, LCD_W, LCD_H);
}

void gfx_box(void (*scene)(void), int x, int y, int w, int h)
{
	int end = y + h > LCD_H ? LCD_H : y + h, right = x + w > LCD_W ? LCD_W : (x + w + 1) & ~1;
	x = x < 0 ? 0 : x & ~1; /* an even number of pixels goes by DMA */
	w = right - x;
	if (w <= 0)
		return;
	for (y = y < 0 ? 0 : y; y < end; y += STRIP_H) {
		g_strip(x, right, y, end - y > STRIP_H ? STRIP_H : end - y);
		scene();
		if (w < LCD_W) /* the panel wants the rectangle in one piece */
			for (int j = 0; j < sh; j++)
				pack(&strip[j * w], &strip[j * LCD_W + x], w);
		player_fill();
		lcd_blit(x, y, w, sh, strip);
	}
}

void gfx_paint(void (*scene)(void), int y, int h) { gfx_box(scene, 0, y, LCD_W, h); }

uint16_t *g_line(int y) { return y >= g_y0 && y < g_y1 ? &strip[(y - sy) * LCD_W] : 0; }
int g_hit(int y, int h) { return y < g_y1 && y + h > g_y0; }

void g_clipx(int x0, int x1)
{
	g_left = x0 < g_x0 ? g_x0 : x0;
	g_right = x1 > g_x1 ? g_x1 : x1;
	fade_l = fade_r = -99;
}

void g_only(int x, int y, int w, int h)
{
	g_x0 = x > sx0 ? x : sx0;
	g_x1 = x + w < sx1 ? x + w : sx1;
	g_y0 = y > sy ? y : sy;
	g_y1 = y + h < sy + sh ? y + h : sy + sh;
	g_clipx(0, LCD_W);
}

static int fade_n;
void g_fade(int left, int right, int n)
{
	fade_l = left;
	fade_r = right;
	fade_n = n;
}

static int faded(int x, int a)
{
	int l = x - fade_l, r = fade_r > 0 ? fade_r - 1 - x : fade_n;
	l = l < r ? l : r;
	return l >= fade_n ? a : l < 0 ? 0 : a * (2 * l + 1) / (2 * fade_n);
}

static __attribute__((noinline)) void blend(int x, int y, uint16_t c, int a)
{
	if (a <= 0 || x < g_left || x >= g_right || y < g_y0 || y >= g_y1)
		return;
	uint16_t *p = &strip[(y - sy) * LCD_W + x];
	a = faded(x, a);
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
		for (int x = g_x0; x < g_x1; x++)
			strip[y * LCD_W + x] = row[x & 3];
	}
}

void g_rect(int x, int y, int w, int h, uint16_t c)
{
	int x1 = x + w > g_right ? g_right : x + w, y1 = y + h > g_y1 ? g_y1 : y + h;
	if (x < g_left) x = g_left;
	if (y < g_y0) y = g_y0;
	for (; y < y1; y++)
		for (int i = x; i < x1; i++) {
			uint16_t *p = &strip[(y - sy) * LCD_W + i];
			*p = g_alpha >= 16 ? c : g_mix(*p, c, g_alpha);
		}
}

int g_corner(int r, int dx, int dy)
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
			int k = g_corner(r, i, j) * g_alpha / 16;
			blend(x + i, a, c, k);
			blend(x + w - 1 - i, a, c, k);
			blend(x + i, b, c, k);
			blend(x + w - 1 - i, b, c, k);
		}
	}
}

/* Of a surface in this colour with light from above, k/16 on the way down */
static uint16_t shade(uint16_t c, int k) { return g_mix(g_mix(c, 0xffff, 5), g_mix(c, 0, 1), k); }

/* How much of the light a pixel gets that is so many 16ths of a pixel outside the edge */
static int light(int d, int shine)
{
	static const uint8_t halo[GLOW] = { 5, 4, 3, 2, 1, 1 };
	if (shine)
		return d <= -8 || d >= 8 + 16 * GLOW ? 0 : halo[d < 8 ? 0 : (d - 8) >> 4];
	return d >= 8 ? 0 : d <= -8 ? 16 : 8 - d;
}

void g_lit(int x, int y, int w, int h, int r, uint16_t c, int shine)
{
	int out = shine ? GLOW : 0;
	if (r * 2 > h) r = h / 2;
	if (r * 2 > w) r = w / 2;
	for (int j = y - out < g_y0 ? g_y0 : y - out; j < y + h + out && j < g_y1; j++) {
		/* twice the distance from the middle of the round corners, above or below */
		int up = 2 * (y + r - j) - 1, low = 2 * (j - y - h + r) + 1, q = up > low ? up : low, n = q > 0 ? r : 0;
		/* 64 steps from above to below: 16 that g_mix() makes, and between two of them their pixels alternate */
		int step = shine ? 0 : (j - y) * 64 / h, a = light(8 * q - 16 * r, shine);
		uint16_t tone[2] = { c, c }, *line = g_line(j);
		for (int i = 0; i < 2 && !shine; i++)
			tone[i] = shade(c, (step >> 2) + ((j & 1 ? 3 - 2 * i : 2 * i) < (step & 3)));
		for (int i = x + n < g_left ? g_left : x + n; a && i < x + w - n && i < g_right; i++)
			line[i] = a >= 16 ? tone[i & 1] : g_mix(line[i], c, a);
		for (int i = -out; i < n; i++) {
			int p = 2 * (r - i) - 1, k = light((q > 0 ? (int)(g_root((float)(p * p + q * q)) * 8) : 8 * p) - 16 * r, shine);
			blend(x + i, j, tone[(x + i) & 1], k);
			blend(x + w - 1 - i, j, tone[(x + w - 1 - i) & 1], k);
		}
	}
}

/* A picture is packed as one long number (tools/mkassets.py): what is still possible for it is parted among the shades, as large a part for
 * each as it is likely after the pixels to the left and above. */
static struct {
	uint32_t at;   /* the next bit */
	uint32_t in, all; /* the number, from the beginning of what is still possible, and how much that is: at least 24 bits */
	uint32_t shades;
	int large;     /* 4: the upper half of the bytes in art_lists */
	int x, rare;   /* where its first pixel is on the display; 1: not all of it is seen, or not everywhere alike */
} pic; /* the one that is being unpacked */

/* the next bits, the first of them at the top */
static inline uint32_t ahead(void)
{
	uint32_t next;
	__builtin_memcpy(&next, &art_bits[pic.at >> 3], 4);
	return __builtin_bswap32(next) << (pic.at & 7);
}

/* A large picture comes without its empty edges, and says first how much that is: at each side (the upper four bits), above and below. */
static uint32_t unpack(const struct icon *i)
{
	uint32_t edges = 0;
	pic.at = i->off * 4u;
	pic.shades = ART_SHADES;
	pic.large = 0;
	if (i->w >= ART_LARGE) {
		edges = ahead() >> 24;
		pic.at += 8;
		pic.shades = ART_GLOW;
		pic.large = 4;
	}
	pic.in = ahead() >> 8;
	pic.at += 24;
	pic.all = 1u << 24;
	return edges;
}

/* Draws the next n rows, from `line` on. `row` has the states that the pixels of the row above have left, and then those of the last one.
 * Most of the time that drawing takes goes into this. */
__attribute__((optimize("O2")))
static void rows(uint8_t *row, int w, int n, uint16_t *line, uint16_t c)
{
	uint32_t in = pic.in, all = pic.all, color = (c | (uint32_t)c << 16) & 0x07e0f81f;
	int large = pic.large;
	for (uint8_t *end = row + w; n-- > 0; line += LCD_W) {
		uint32_t state = 0;
		uint8_t *at = row;
		do {
			const uint8_t *part = art_parts[art_lists[*at][state] >> large & 15];
			uint32_t step = all >> 8;
			all = step * *part;
			if (in < all) { /* nothing to draw */
				state = art_states[state][0];
			} else {
				int v = 0;
				do {
					in -= all;
					all = step * *++part;
					v++;
				} while (in >= all);
				state = art_states[state][v];
				int a = pic.shades >> 4 * v & 15, x = pic.x + (at - row);
				if (!pic.rare || (x >= g_left && x < g_right && a > g_floor && (a = faded(x, a)))) {
					uint16_t *p = line + (at - row);
					uint32_t to = c;
					if (a < 15) {
						to = (((*p | (uint32_t)*p << 16) & 0x07e0f81f) * (uint32_t)(16 - a) + color * (uint32_t)a) >> 4 & 0x07e0f81f;
						to |= to >> 16;
					}
					*p = (uint16_t)to;
				}
			}
			if (__builtin_expect(all < 1u << 24, 0)) {
				all <<= 8;
				in = in << 8 | ahead() >> 24;
				pic.at += 8;
			}
			*at++ = (uint8_t)state;
		} while (at != end);
	}
	pic.in = in;
	pic.all = all;
}

static void alpha(const struct icon *icon, int x, int y, uint16_t top, uint16_t low)
{
	uint8_t row[64];
	uint32_t edges = unpack(icon);
	int side = (int)(edges >> 4), end = edges & 15, w = icon->w - 2 * side, h = icon->h - 2 * end;
	x += side;
	y += end;
	if (y + h <= g_y0 || x + w <= g_left || x >= g_right || y >= g_y1)
		return;
	memset(row, ART_ABOVE, (size_t)w);
	pic.x = LCD_W; /* what is above the strip is not drawn, but what is below needs its states */
	pic.rare = 1;
	int over = y < g_y0 ? g_y0 - y : 0, n = (y + h > g_y1 ? g_y1 - y : h) - over;
	uint16_t *line = strip + (y + over - sy) * LCD_W + x;
	rows(row, w, over, line, 0);
	pic.x = x;
	pic.rare = g_floor || x < g_left || x + w > g_right || x < fade_l + fade_n || (fade_r > 0 && x + w > fade_r - fade_n);
	if (low == top)
		rows(row, w, n, line, top);
	else for (int j = 0; j < n; j++, line += LCD_W)
		rows(row, w, 1, line, g_mix(top, low, (over + j + end) * 16 / icon->h));
}

void g_icon(const struct icon *i, int x, int y, uint16_t c) { alpha(i, x, y, c, c); }
void g_sign(const struct icon *i, int x, int y, uint16_t c) { alpha(i, x, y, g_mix(c, 0xffff, 5), g_mix(c, 0, 1)); }

/* Between the pixels of the picture its values run evenly. That alone would look blurred, so all that is more than its glow gets steep
 * edges again: a line stays a line, however large it becomes. Two rows of the picture are there at a time, with an empty pixel around
 * them, four pixels in a word. */
void g_large(const struct icon *i, int x, int y, int size, uint16_t c)
{
	uint32_t above[9], below[9] = { 0 }, edges = unpack(i);
	uint8_t states[32];
	memset(states, ART_ABOVE, sizeof(states));
	pic.rare = 0;
	int side = (int)(edges >> 4), over = edges & 15, step = i->w * 4096 / size, half = 2048 + step / 2;
	int from = g_left > x ? g_left - x : 0, to = g_right < x + size ? g_right - x : size;
	for (int r = 0, v = half, end = y + size < g_y1 ? y + size : g_y1, j = y; j < end; r++) {
		memcpy(above, below, sizeof(above));
		memset(below, 0, sizeof(below));
		if (r >= over && r < i->h - over) {
			uint16_t line[32] = { 0 };
			rows(states, i->w - 2 * side, 1, line, 16); /* drawn with a color that leaves just the shade, or 16 instead of 15 */
			for (int k = 0; k < i->w - 2 * side; k++)
				((uint8_t *)below)[1 + side + k] = (uint8_t)(line[k] - (line[k] >> 4));
		}
		for (; v >> 12 == r && j < end; v += step, j++) {
			uint16_t *line = g_line(j), tone = g_floor ? c : shade(c, (j - y) * 16 / size);
			uint32_t row[9], low = v >> 8 & 15;
			if (!line)
				continue;
			for (int k = 0; k < 9; k++)
				row[k] = above[k] * (16 - low) + below[k] * low;
			for (int k = from, u = half + from * step; k < to; k++, u += step) {
				const uint8_t *p = (const uint8_t *)row + (u >> 12);
				int is = p[0] * 16 + (p[1] - p[0]) * (u >> 8 & 15);
				is = (is > 6 * 256 ? 3 * is - 12 * 256 : is) >> 8;
				if (is > g_floor)
					line[x + k] = g_mix(line[x + k], tone, is < 15 ? is : 16);
			}
		}
	}
}

/* A letter of the font file (glyphs.c), its left upper corner at x, y: 16 rows, or 14 wide ones. Its pixels are there or not,
 * which looks rough beside our own: so outer corners are drawn weaker, the steps of slanted lines are filled a little, and every
 * stroke gets some weight on its right side; much of it makes the letter bold. Returns the number of the first row with a pixel. */
int g_shape(const uint8_t *rows, int wide, int x, int y, int bold, uint16_t c)
{
	uint32_t up, row = 0, down = 0, step = 0;
	int first = 16;
	for (int j = -1; j < 16; j++) {
		up = row; /* the leftmost pixel is bit 16 */
		row = down;
		down = 0;
		if (j < (wide ? 13 : 15)) {
			down = (uint32_t)*rows++ << 9;
			if (wide)
				down |= (uint32_t)*rows++ << 1;
		}
		if (row && first > j)
			first = j;
		uint32_t fill = step, side = row >> 1 & ~row;
		step = (row ^ row >> 1) & (down ^ down >> 1) & (row ^ down); /* two pixels that touch at a corner */
		fill = ((fill | step) | (fill | step) << 1) & ~row;
		if (!g_hit(y + j, 1))
			continue;
		for (uint32_t todo = row | fill | side; todo; ) {
			int i = 31 - __builtin_clz(todo), a = 0;
			uint32_t b = 1u << i;
			todo ^= b;
			if (row & b)
				a = (row >> 1 ^ row << 1) & (up ^ down) & b ? 12 : 15;
			if (fill & b)
				a = 5;
			if (side & b)
				a += bold ? 11 : 3;
			blend(x + 16 - i, y + j, c, a);
		}
	}
	return first;
}
