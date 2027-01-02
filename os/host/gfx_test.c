/* Host test: every glyph and icon, drawn through the real unpacking code, equals its unpacked original, light on dark and dark on light, also enlarged; a text drawn
 * in two pieces, parted anywhere, equals the whole; and the solids of solid.h have their corners and edges, however they are turned. */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "gfx.h"
#include "ui.h"
#include "assets_raw.h"
#include "nand.h"
static uint16_t got[LCD_H][LCD_W];
static int odd; /* the display's DMA takes two pixels at a time */
void lcd_blit(int x, int y, int w, int h, const uint16_t *p)
{
	odd += w & 1;
	for (int j = 0; j < h; j++)
		memcpy(&got[y + j][x], p + j * w, (size_t)w * 2);
}
void player_fill(void) {}
int ui_button(int x, int y, const struct icon *sign, const char *word) { (void)y, (void)sign, (void)word; return x; }
static unsigned at;
static int X, Y, size; /* 0 = as large as it is */
static uint16_t ground, ink = 0xffff;
static void scene(void)
{
	g_rect(0, 0, LCD_W, LCD_H, ground);
	if (size) {
		g_large(raw[at].i, X, Y, size, 0xffff);
	} else if (raw[at].f) {
		const struct glyph *g = &raw[at].f->gl[raw[at].n];
		g_glyph(raw[at].f, g, X - g->xo, Y - g->yo, ink);
	} else {
		g_icon(raw[at].i, X, Y, ink);
	}
}

/* a font file: its letters are 8 pixels wide, or 14 */
int nand_system(uint32_t sector, uint32_t count, void *buf)
{
	uint8_t *b = buf;
	memset(b, 0, count * 512);
	if (sector == 1) {
		memcpy(b, "UNICODE FON", 11);
		memcpy(b + 16, (uint32_t[]){ 100, 0x10000 * 33 }, 8);
	}
	for (uint32_t i = 0; sector >= 100 && i < count * 512; i++) {
		uint32_t place = (sector - 100) * 512 + i, c = place / 33, r = place % 33, two = c >= 0x3041 && c < 0xd7a4;
		b[i] = (uint8_t)(r == 32 ? two ? 14 : 8 : r < 2 || r > 29 || (!two && r > 15) ? 0 : (c * 40503u + r * 9973u) >> 7 & (two && r & 1 ? 0xfc : 0xff));
	}
	return 0;
}

static const struct font *font;
static const char *text;
static void written(void)
{
	g_rect(0, 0, LCD_W, LCD_H, 0);
	g_text(font, X, Y, text, 0xffff);
}

static int pieces(void)
{
	static const char *const texts[] = { "Đường về nhà của những người Ữ ẵ ặ ỗ ợ", "Příliš žluťoučký kůň ďábelské ódy", "ĺ ľ Ľ ť ĩ ï ị ī́ î́ ǰ J", "ẾẾ ỜỜ ỮỮ ƯƠ",
		"Zażółć gęślą jaźń ŁÓDŹ", "ΰ ΐ ϊ Ώ Ή", "Ќерка ѓ Ґ ї", "周杰倫 七里香", "봄날", "ความรักทำให้", "שלום (עולם) 12", "سألوني الناس", "J&?@" };
	static uint16_t whole[LCD_H][LCD_W];
	int n = 0;
	for (unsigned t = 0; t < 2 * sizeof(texts) / sizeof(texts[0]); t++) {
		font = t & 1 ? &f_bold : &f_body;
		text = texts[t / 2];
		for (X = 7; X > -60; X -= 23) {
			Y = 31;
			gfx_box(written, 0, 20, LCD_W, 40);
			memcpy(whole, got, sizeof(got));
			for (int cut = 1; cut < LCD_W; cut++, n++) {
				memset(got[20], 0x55, sizeof(got[0]) * 40);
				gfx_box(written, 0, 20, cut, 40);
				gfx_box(written, cut, 20, LCD_W - cut, 40);
				if (memcmp(whole[20], got[20], sizeof(got[0]) * 40))
					return printf("\"%s\", parted at %d - %d: another picture\n", text, cut, X), 0;
			}
			for (int cut = 21; cut < 60; cut++, n++) {
				gfx_box(written, 0, 20, LCD_W, cut - 20);
				gfx_box(written, 0, cut, LCD_W, 60 - cut);
				if (memcmp(whole[20], got[20], sizeof(got[0]) * 40))
					return printf("\"%s\", parted in row %d: another picture\n", text, cut - Y), 0;
			}
		}
	}
	return n;
}

/* of the original: there is nothing around it */
static int value(int row, int column)
{
	int w = raw[at].i->w;
	char d[2] = { row < 0 || row >= raw[at].i->h || column < 0 || column >= w ? '0' : raw[at].px[row * w + column], 0 };
	return (int)strtol(d, 0, 16);
}

/* so strong are its shades there: 10 is all of the color, and more than that is what matters most in it */
static int strength(int row, int column)
{
	int is = value(row, column);
	return ((is == ART_HOT ? 24 : is == 15 ? 16 : is) * 5 + 4) >> 3;
}

static int enlarged(void)
{
	static const int sizes[] = { 60, 46, 30, 23 }, where[][2] = { { 0, 0 }, { 34, 47 }, { -9, 101 }, { 97, 133 } };
	int n = 0;
	g_floor = 1; /* all of one colour */
	for (at = 0; at < sizeof(raw) / sizeof(raw[0]); at++) {
		const struct icon *i = raw[at].i;
		if (!i || i->w != i->h || i->w > 33)
			continue;
		for (unsigned k = 0; k < 16; k++, n++) {
			size = sizes[k & 3];
			X = where[k >> 2][0];
			Y = where[k >> 2][1];
			gfx_paint(scene, 0, LCD_H);
			int step = i->w * 4096 / size;
			for (int y = 0; y < LCD_H; y++)
				for (int x = 0; x < LCD_W; x++) {
					int in = x >= X && x < X + size && y >= Y && y < Y + size;
					int v = 2048 + step / 2 + (y - Y) * step, u = 2048 + step / 2 + (x - X) * step, r = v >> 12, c = u >> 12;
					int low = v >> 8 & 15, right = u >> 8 & 15, is = 0;
					if (in)
						is = ((strength(r - 1, c - 1) * (16 - low) + strength(r, c - 1) * low) * (16 - right)
							+ (strength(r - 1, c) * (16 - low) + strength(r, c) * low) * right) * 13 >> 3;
					is = (is > 6 * 256 ? 3 * is - 12 * 256 : is) >> 8;
					if (got[y][x] != (is <= 1 ? 0 : g_mix(0, 0xffff, is < 15 ? is : 16)))
						return printf("picture %u, %d pixels wide: wrong at %d,%d\n", at, size, x - X, y - Y), 0;
				}
		}
	}
	g_floor = size = 0;
	return n;
}

#include "solid.h"
void sim_must(int ok, const char *what) { (void)ok, (void)what; } /* solids_right() lets them lean as they like */
static const struct theme night = { .accent = RGB(0x1f, 0xe5, 0xdb), .text = 0xffff }, page = { .bg = 0xffff, .text = 0, .accent = RGB(0x20, 0x40, 0x80), .bg2 = 0xffff };
const struct theme *T = &night;
static int which, middle[2], turned[4];
static void scene_solid(void)
{
	int star[3];
	g_grad(T->bg, T->bg2);
	solid(which, middle[0], middle[1], turned[3], turned[0], turned[1], turned[2], 16);
	struct view round = { middle[0], middle[1], turned[3] * 2, turned[1], turned[2], 16 };
	solid_orbit(&round, turned[0], star);
}

/* As many corners and edges as there have to be, all corners alike, and drawn in parts it is the same as whole. Returns how many pictures were looked at, 0 = wrong */
/* a triangle as it is seen: its middle, how far from there its corners are, and which way it points, 0 to 120 degrees */
struct face { int of[3]; double x, y, r, skew, way; };
static struct face face_seen(const struct corner *c, struct face f)
{
	double least = 1e9, most = 0, s = 0, k = 0;
	f.x = f.y = f.r = 0;
	for (int i = 0; i < 3; i++)
		f.x += c[f.of[i]].seen[0] / 3., f.y += c[f.of[i]].seen[1] / 3.;
	for (int i = 0; i < 3; i++) {
		double u = c[f.of[i]].seen[0] - f.x, v = c[f.of[i]].seen[1] - f.y, far = hypot(u, v);
		least = far < least ? far : least;
		most = far > most ? far : most;
		f.r += far / 3;
		s += sin(3 * atan2(v, u));
		k += cos(3 * atan2(v, u));
	}
	f.skew = most / (least + 1e-3);
	f.way = atan2(s, k) / M_PI * 60;
	return f;
}

/* Two triangles in each other, one of them upside down, are a star with six points. That none of the solids looks like one, however far it has turned and
 * however it leans as far as it may: how near the middles of two such triangles come to each other, in parts of the way from there to a corner */
static double no_star(void)
{
	double least = 9;
	for (int shape = 0; shape < SOLIDS; shape++) {
		int n = 0, leans = SOLID_FACES(shape) ? SOLID_LEANS : 32768;
		struct corner c[CORNERS];
		struct face f[64];
		struct view view = { 0, 0, 4000, 0, 0, 16 };
		int all = solid_corners(c, shape, 0, &view);
		for (int i = 0; i < all; i++)
			for (int j = 0; j < i; j++)
				for (int k = 0; k < j; k++)
					if (solid_edge(shape, &c[i], &c[j]) && solid_edge(shape, &c[j], &c[k]) && solid_edge(shape, &c[k], &c[i]) && n < 64)
						f[n++] = (struct face){ .of = { i, j, k } };
		for (view.tilt = -leans; n && view.tilt <= leans; view.tilt += 200)
			for (int spin = 0; spin < 65536; spin += 128) {
				solid_corners(c, shape, spin, &view);
				for (int i = 0; i < n; i++) {
					f[i] = face_seen(c, f[i]);
					for (int j = 0; j < i; j++) {
						double way = fabs(f[i].way - f[j].way), r = (f[i].r + f[j].r) / 2, apart = hypot(f[i].x - f[j].x, f[i].y - f[j].y) / r;
						int common = 0;
						for (int k = 0; k < 9; k++)
							common += f[i].of[k / 3] == f[j].of[k % 3];
						if (!common && fabs(way - 60) < 20 && f[i].skew < 1.7 && f[j].skew < 1.7 && f[i].r < 1.8 * f[j].r && f[j].r < 1.8 * f[i].r && apart < least)
							least = apart;
					}
				}
			}
	}
	return least;
}

static int solids_right(void)
{
	static const int corners[] = { 4, 6, 8, 12, 14, 20, 16 }, edges[] = { 6, 12, 12, 24, 24, 30, 32 };
	static uint16_t whole[LCD_H][LCD_W];
	int n = 0;
	for (int i = 0; i < 6000; i++) {
		struct corner c[CORNERS];
		int at[CORNERS] = { 0 }, all, lines = 0, x0 = rand() % LCD_W, y0 = rand() % LCD_H, light = 0;
		which = i % SOLIDS;
		for (int k = 0; k < 4; k++)
			turned[k] = k < 3 ? rand() % 200000 - 100000 : rand() % (i & 8 ? 40 * 16 : 400 * 16);
		middle[0] = (rand() % 200 - 36) * 16 + rand() % 16;
		middle[1] = (rand() % 240 - 40) * 16 + rand() % 16;
		struct view view = { middle[0], middle[1], turned[3], turned[1], turned[2], 16 };
		all = solid_corners(c, which, turned[0], &view);
		for (int a = 0; a < all; a++) {
			for (int b = 0; b < a; b++) {
				int is = solid_edge(which, &c[a], &c[b]);
				lines += is;
				at[a] += is;
				at[b] += is;
			}
			if (c[a].seen[2] < 20 || c[a].seen[2] > 260)
				return printf("solid %d: light %d\n", which, c[a].seen[2]), 0;
		}
		for (int a = 0; a < all; a++)
			if (which == RHOMBIC ? at[a] != 3 && at[a] != 4 : at[a] * all != 2 * lines)
				return printf("solid %d: %d edges at one corner\n", which, at[a]), 0;
		if (all != corners[which] || lines != edges[which])
			return printf("solid %d: %d corners, %d edges\n", which, all, lines), 0;
		if (i % 4)
			continue;
		T = i & 4 ? &night : &page;
		gfx_paint(scene_solid, 0, LCD_H);
		memcpy(whole, got, sizeof(got));
		gfx_box(scene_solid, x0, y0, 1 + rand() % LCD_W, 1 + rand() % LCD_H);
		if (memcmp(whole, got, sizeof(got)))
			return printf("solid %d: a part of it is not like the whole\n", which), 0;
		for (int k = 0; k < LCD_W * LCD_H; k++)
			light += got[k / LCD_W][k % LCD_W] != T->bg;
		if (!light && turned[3] > 160 && turned[3] < 500 && middle[0] > 0 && middle[0] < LCD_W * 16 && middle[1] > 0 && middle[1] < LCD_H * 16)
			return printf("solid %d: nothing to be seen\n", which), 0;
		n++;
	}
	return n;
}

int main(void)
{
	static const int where[][2] = { { 0, 0 }, { 40, 13 }, { -5, 31 }, { 120, 70 }, { 60, -4 }, { 50, 152 } }; /* cut by strips and edges */
	unsigned long px = 0;
	glyphs_start();
	for (at = 0; at < sizeof(raw) / sizeof(raw[0]); at++) {
		int w = raw[at].f ? raw[at].f->gl[raw[at].n].w : raw[at].i->w, h = raw[at].f ? raw[at].f->gl[raw[at].n].h : raw[at].i->h;
		if (strlen(raw[at].px) != (size_t)(w * h))
			return printf("picture %u: wrong size\n", at), 1;
		for (unsigned k = 0; k < 2 * sizeof(where) / sizeof(where[0]); k++) {
			X = where[k / 2][0];
			Y = where[k / 2][1];
			ground = k & 1 ? 0xffff : 0;
			ink = k & 1 ? 0x0082 : 0xffff;
			gfx_paint(scene, 0, LCD_H);
			for (int y = 0; y < LCD_H; y++)
				for (int x = 0; x < LCD_W; x++, px++) {
					int in = x >= X && x < X + w && y >= Y && y < Y + h;
					char d[2] = { in ? raw[at].px[(y - Y) * w + x - X] : '0', 0 };
					int a = (int)strtol(d, 0, 16);
					if ((k & 1) && w < ART_LARGE)
						a += (const uint8_t[16]){ [3] = 2, [6] = 2, [9] = 2, [12] = 1 }[a];
					if (got[y][x] != (a >= ART_HOT ? ink : g_mix(ground, ink, a)))
						return printf("picture %u: wrong at %d,%d\n", at, x - X, y - Y), 1;
				}
		}
	}
	static uint16_t whole[LCD_H][LCD_W];
	unsigned n = at;
	at = ground = 0;
	ink = 0xffff;
	X = Y = 20;
	gfx_paint(scene, 0, LCD_H);
	memcpy(whole, got, sizeof(got));
	for (int i = 0; i < 3000; i++) { /* a part of it */
		int x0 = rand() % (LCD_W + 20) - 20, y0 = rand() % (LCD_H + 20) - 20, x1 = x0 + 1 + rand() % LCD_W, y1 = y0 + 1 + rand() % LCD_H;
		memset(got, 0x55, sizeof(got));
		gfx_box(scene, x0, y0, x1 - x0, y1 - y0);
		for (int y = 0; y < LCD_H; y++)
			for (int x = 0; x < LCD_W; x++)
				if (got[y][x] != whole[y][x] && (got[y][x] != 0x5555 || (x >= x0 && x < x1 && y >= y0 && y < y1)))
					return printf("%d,%d to %d,%d: wrong at %d,%d\n", x0, y0, x1, y1, x, y), 1;
	}
	int large = enlarged(), texts = pieces(), solid_ones = solids_right();
	double apart = no_star();
	if (apart < .4)
		printf("a solid looks like a star with six points: %.2f\n", apart);
	if (!large || !texts || !solid_ones || odd || apart < .4)
		return printf("%s\n", odd ? "an odd number of pixels" : "FAILED"), 1;
	printf("gfx_test: %u pictures, %lu pixels, all equal, %d enlarged; %d texts in two pieces; %d solids, none like a star (%.2f)\n", n, px, large, texts, solid_ones, apart);
	return 0;
}
