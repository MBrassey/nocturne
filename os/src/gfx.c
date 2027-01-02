#include <string.h>
#include "gfx.h"
#include "player.h"
#include "ui.h"
uint16_t strip[STRIP_H * LCD_W] LOWBSS;
int g_sx0, g_sx1, g_sy, g_sh;
static int fade_l, fade_r;
void (*g_over)(void) EXTRA;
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
	g_sx0 = x0;
	g_sx1 = x1;
	g_sy = y;
	g_sh = h;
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
		if (g_over)
			g_over();
		if (w < LCD_W) /* the panel wants the rectangle in one piece */
			for (int j = 0; j < g_sh; j++)
				pack(&strip[j * w], &strip[j * LCD_W + x], w);
		player_fill();
		lcd_blit(x, y, w, g_sh, strip);
	}
}

void gfx_paint(void (*scene)(void), int y, int h) { gfx_box(scene, 0, y, LCD_W, h); }

uint16_t *g_line(int y) { return y >= g_y0 && y < g_y1 ? &strip[(y - g_sy) * LCD_W] : 0; }
int g_hit(int y, int h) { return y < g_y1 && y + h > g_y0; }

void g_clipx(int x0, int x1)
{
	g_left = x0 < g_x0 ? g_x0 : x0;
	g_right = x1 > g_x1 ? g_x1 : x1;
	fade_l = fade_r = -99;
}

void g_only(int x, int y, int w, int h)
{
	g_x0 = x > g_sx0 ? x : g_sx0;
	g_x1 = x + w < g_sx1 ? x + w : g_sx1;
	g_x1 = g_x1 < g_x0 ? g_x0 : g_x1; /* or what is as wide as from one to the other (cover_draw()) would be endless */
	g_y0 = y > g_sy ? y : g_sy;
	g_y1 = y + h < g_sy + g_sh ? y + h : g_sy + g_sh;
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
	uint16_t *p = &strip[(y - g_sy) * LCD_W + x];
	a = faded(x, a);
	*p = a >= 15 ? c : g_mix(*p, c, a);
}

#define WIDE(c) (((c) | (uint32_t)(c) << 16) & 0x07e0f81f) /* its three channels, with room behind each */

/* In 32 steps, and between two shades of a channel the pixels take turns. So each row repeats its first four pixels */
void g_grad(uint16_t t, uint16_t b)
{
	for (int y = g_y0; y < g_y1; y++) {
		uint32_t k = (uint32_t)y / (LCD_H / 32), from = WIDE(t) * (32 - k) + WIDE(b) * k;
		uint16_t *to = &strip[(y - g_sy) * LCD_W + g_x0];
		for (int i = 0, x = g_x0; x < g_x1 && i < 4; x++) {
			uint32_t is = (from + (uint32_t)g_turn(x, y) * 0x401002u) >> 5 & 0x07e0f81f;
			to[i++] = (uint16_t)(is | is >> 16);
		}
		pack(to + 4, to, g_x1 - g_x0 - 4);
	}
}

void g_rect(int x, int y, int w, int h, uint16_t c)
{
	int x1 = x + w > g_right ? g_right : x + w, y1 = y + h > g_y1 ? g_y1 : y + h;
	if (x < g_left) x = g_left;
	if (y < g_y0) y = g_y0;
	for (; y < y1; y++)
		for (int i = x; i < x1; i++) {
			uint16_t *p = &strip[(y - g_sy) * LCD_W + i];
			*p = g_alpha >= 16 ? c : g_mix(*p, c, g_alpha);
		}
}

int g_corner(int r, int dx, int dy)
{
	float x = (float)(r - dx) - .5f, y = (float)(r - dy) - .5f;
	int k = (int)(((float)r + .5f - g_root(x * x + y * y)) * 16);
	return k < 0 ? 0 : k > 16 ? 16 : k;
}

/* light: how much each pixel gets, in 64ths. It is mixed in 32 steps, and between two of them the pixels alternate; so do the two colors. */
__attribute__((noinline, optimize("O2")))
static void shine(uint16_t *to, const uint8_t *light, const uint8_t *end, const uint16_t *tone, uint32_t odd)
{
	uint32_t color = (tone[odd] | (uint32_t)tone[odd] << 16) & 0x07e0f81f, next = (tone[!odd] | (uint32_t)tone[!odd] << 16) & 0x07e0f81f;
	for (next ^= color; light < end; odd ^= 1, color ^= next) {
		uint32_t k = (*light++ + odd) >> 1, is = (*to | (uint32_t)*to << 16) & 0x07e0f81f;
		is = (is * (32 - k) + color * k) >> 5 & 0x07e0f81f;
		*to++ = (uint16_t)(is | is >> 16);
	}
}

/* v, but not less than 0, and no more than so many bits hold */
#ifdef SIM
#define WITHIN(v, bits) ((v) < 0 ? 0 : (v) >> (bits) ? (1 << (bits)) - 1 : (v))
#else
#define WITHIN(v, bits) ({ int is; __asm__("usat %0, %1, %2" : "=r"(is) : "I"(bits), "r"(v)); is; })
#endif

void g_lit(int x, int y, int w, int h, int r, uint16_t c, int how)
{
	uint8_t all[18 + GLOW + LCD_W + GLOW + 18] = { 0 }, *light = all + 18; /* around it there is room for the ring's point of light */
	int out = ((how + 1) & 2) * (GLOW / 2), last = w + 2 * out - 1, ring = h > 30 ? 32 : 26;
	r += !r; /* 0 is a box with square corners: it would count as nothing but edge, and have half its light */
	if (r * 2 > h) r = (h + 1) / 2;
	if (r * 2 > w) r = (w + 1) / 2;
	int px = r - 2, py = 2 * y + 2; /* that is so far from the right edge, and here, in halves of a pixel */
	if (w == 2 * r) {
		px = r >> 2;
		py += 3 * r >> 2;
	}
	px = w + out - px;
	x -= out;
	for (int j = y - out < g_y0 ? g_y0 : y - out; j < y + h + out && j < g_y1; j++) {
		int at = 2 * (j - y) + 1, q = __builtin_abs(at - h) - h + 2 * r, step = WITHIN((at - 1) * 32 / h, 6), i = r + out, k;
		uint16_t tone[2]; /* 64 steps from above to below: 16 that g_mix() makes, and between two of them their pixels alternate */
		for (k = 0; k < 2; k++)
			tone[k] = how & 1 ? c : g_shade(c, (step + 3 - 2 * k - (j & 1)) >> 2);
		q &= ~(q >> 31);
		/* from the round corners outwards, both sides alike. `in`: so far inside the edge, in 16ths of a pixel, and 8 more */
		for (int p = -1; i >= 0; p += 2, i--) {
			int in = 16 * r + 8 - (int)g_root((float)((q * q + (p < 0 ? 0 : p * p)) * 64));
			k = WITHIN((how < 0 ? 28 : 4 * out - 2) + (in * 9 >> 5), 6);
			if (how != 1)
				k += ((64 - k) * WITHIN(4 * in, 6) + 63) >> 6;
			if (how < 0) /* the ring shines into the glass, too */
				k -= ((66 + ((how - 1) * (200 - step) >> 10)) * WITHIN(142 + in - ring, 8) >> 8) * WITHIN(4 * (in - ring), 6) >> 6;
			light[i] = light[last - i] = (uint8_t)(k * g_alpha >> 4);
			if (p < 0 && last > 2 * i)
				memset(light + i, light[i], (size_t)(last - 2 * i));
		}
		int from = x < g_left ? g_left - x : 0, to = x + last < g_right ? last + 1 : g_right - x, near = 2 * j + 1 - py;
		shine(g_line(j) + x + from, light + from, light + to, tone, (uint32_t)(from + x + j) & 1);
		for (int o = -35; how < 0 && near < 36 && o < 36; o += 2) {
			int d = o * o + near * near, a = 620 / (d + 24) - 2, white = (light[px + (o >> 1)] - 40) * WITHIN(1280 - d, 11) >> 11;
			blend(x + px + (o >> 1), j, T->text, a > white ? a : white);
		}
	}
}

void g_rrect(int x, int y, int w, int h, int r, uint16_t c) { g_lit(x, y, w, h, r, c, 3); }

/* A picture is packed as one long number (tools/mkassets.py): what is still possible for it is parted among the shades, as large a part for
 * each as it is likely after the pixels to the left and above. */
static struct {
	uintptr_t at;  /* the next bit, counted from address 0 on: a picture may lie anywhere */
	uint32_t in, all; /* the number, from the beginning of what is still possible, and how much that is: at least 24 bits */
	uint32_t shades;
	int large;     /* 4: the upper half of the bytes in art_lists */
	int x, rare;   /* where its first pixel is on the display; 1: not all of it is seen, or not everywhere alike */
	uint16_t hot;  /* the color of what matters most in it: ART_HOT */
} pic; /* the one that is being unpacked */

#define ART(i) ((uintptr_t)art_bits * 8 + (i)->off * 4u) /* where the picture of an icon lies */

/* the next bits, the first of them at the top */
static inline uint32_t ahead(void)
{
	uint32_t next;
	__builtin_memcpy(&next, (const void *)(pic.at >> 3), 4);
	return __builtin_bswap32(next) << (pic.at & 7);
}

/* A large picture comes without its empty edges, and says first how much that is: at each side (the upper four bits), above and below. */
static uint32_t unpack(uintptr_t at, int w)
{
	uint32_t edges = 0;
	pic.at = at;
	pic.shades = ART_SHADES;
	pic.large = 0;
	if (w >= (int)ART_LARGE) {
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

/* A dot of a picture: x on the display, p in the strip, a 16ths of the color c; `color` is the same one, parted as in shine() */
static inline __attribute__((always_inline, optimize("O2"))) void dot(uint16_t *p, int x, int a, uint16_t c, uint32_t color)
{
	uint32_t to = c;
	if (pic.rare && (x < g_left || x >= g_right || a <= g_floor || !(a = faded(x, a))))
		return;
	if (a == ART_HOT) {
		to = pic.hot;
	} else if (a < ART_HOT) {
		to = (((*p | (uint32_t)*p << 16) & 0x07e0f81f) * (uint32_t)(16 - a) + color * (uint32_t)a) >> 4 & 0x07e0f81f;
		to |= to >> 16;
	}
	*p = (uint16_t)to;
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
				dot(line + (at - row), pic.x + (at - row), pic.shades >> 4 * v & 15, c, color);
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

static void alpha(uintptr_t at, int x, int y, int wide, int high, uint16_t c, uint16_t hot)
{
	uint8_t row[64];
	uint32_t edges = unpack(at, wide);
	if (!pic.large && !(c & 0x8600)) /* a dark color: what it lies on is light */
		pic.shades = ART_DARK;
	int side = (int)(edges >> 4), end = edges & 15, w = wide - 2 * side, h = high - 2 * end;
	x += side;
	y += end;
	if (y + h <= g_y0 || x + w <= g_left || x >= g_right || y >= g_y1)
		return;
	memset(row, ART_ABOVE, (size_t)w);
	pic.x = LCD_W; /* what is above the strip is not drawn, but what is below needs its states */
	pic.rare = 1;
	pic.hot = hot;
	int over = y < g_y0 ? g_y0 - y : 0, n = (y + h > g_y1 ? g_y1 - y : h) - over;
	uint16_t *line = strip + (y + over - g_sy) * LCD_W + x;
	rows(row, w, over, line, 0);
	pic.x = x;
	pic.rare = g_floor || x < g_left || x + w > g_right || x < fade_l + fade_n || (fade_r > 0 && x + w > fade_r - fade_n);
	rows(row, w, n, line, c);
}

void g_packed(const uint8_t *bits, int x, int y, int w, int h, uint16_t c) { alpha((uintptr_t)bits * 8, x, y, w, h, c, c); }
void g_glyph(const struct font *f, const struct glyph *g, int x, int y, uint16_t c)
{
	alpha((uintptr_t)f->art * 8 + g->off * 4u, x + g->xo, y + g->yo, g->w + f->plus, g->h + f->plus, c, c);
}
void g_icon(const struct icon *i, int x, int y, uint16_t c) { alpha(ART(i), x, y, i->w, i->h, c, c); }
void g_sign(const struct icon *i, int x, int y, uint16_t c) { alpha(ART(i), x, y, i->w, i->h, c, T->text); }

/* Between the pixels of the picture its values run evenly. That alone would look blurred, so all that is more than its glow gets steep
 * edges again: a line stays a line, however large it becomes. Two rows of the picture are there at a time, with an empty pixel around
 * them, four pixels in a word: 10 is all of the color, and from there to 15 it becomes that of ART_HOT. */
void g_large(const struct icon *i, int x, int y, int size, uint16_t c)
{
	uint32_t above[9], below[9] = { 0 }, edges = unpack(ART(i), i->w);
	uint8_t states[32];
	memset(states, ART_ABOVE, sizeof(states));
	pic.rare = 0;
	pic.hot = 24;
	int side = (int)(edges >> 4), over = edges & 15, step = i->w * 4096 / size, half = 2048 + step / 2;
	int from = g_left > x ? g_left - x : 0, to = g_right < x + size ? g_right - x : size;
	int last = y + size * i->h / i->w;
	for (int r = 0, v = half, end = last < g_y1 ? last : g_y1, j = y; j < end; r++) {
		memcpy(above, below, sizeof(above));
		memset(below, 0, sizeof(below));
		if (r >= over && r < i->h - over) {
			uint16_t line[32] = { 0 };
			rows(states, i->w - 2 * side, 1, line, 16); /* drawn with a color that leaves just the shade, 16 instead of 15, or pic.hot */
			for (int k = 0; k < i->w - 2 * side; k++)
				((uint8_t *)below)[1 + side + k] = (uint8_t)((line[k] * 5 + 4) >> 3);
		}
		for (; v >> 12 == r && j < end; v += step, j++) {
			uint16_t *line = g_line(j), tone = g_floor ? c : g_shade(c, (j - y) * 16 / size);
			uint32_t row[9], low = v >> 8 & 15;
			if (!line)
				continue;
			for (int k = 0; k < 9; k++)
				row[k] = above[k] * (16 - low) + below[k] * low;
			for (int k = from, u = half + from * step; k < to; k++, u += step) {
				const uint8_t *p = (const uint8_t *)row + (u >> 12);
				int v = p[0] * 16 + (p[1] - p[0]) * (u >> 8 & 15), is = v * 13 >> 3, heat = g_floor ? 0 : (v - 2944) >> 5;
				is = (is > 6 * 256 ? 3 * is - 12 * 256 : is) >> 8;
				if (is > g_floor)
					line[x + k] = g_mix(line[x + k], heat > 0 ? g_mix(tone, T->text, heat < 16 ? heat : 16) : tone, is < 15 ? is : 16);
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
