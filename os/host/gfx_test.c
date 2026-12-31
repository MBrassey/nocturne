/* Host test: every glyph and icon, drawn through the real unpacking code, equals its unpacked original, also enlarged; and a text drawn
 * in two pieces, parted anywhere, equals the whole. */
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
static void scene(void)
{
	g_rect(0, 0, LCD_W, LCD_H, 0);
	if (size) {
		g_large(raw[at].i, X, Y, size, 0xffff);
	} else if (raw[at].f) {
		const struct glyph *g = &raw[at].f->gl[raw[at].n];
		struct icon i = { (uint16_t)(raw[at].f->base + g->off), (uint8_t)g->w, (uint8_t)g->h };
		g_icon(&i, X, Y, 0xffff);
	} else {
		g_icon(raw[at].i, X, Y, 0xffff);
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

static int enlarged(void)
{
	static const int sizes[] = { 60, 46, 30, 23 }, where[][2] = { { 0, 0 }, { 34, 47 }, { -9, 101 }, { 97, 133 } };
	int n = 0;
	g_floor = 1; /* all of one colour */
	for (at = 0; at < sizeof(raw) / sizeof(raw[0]); at++) {
		const struct icon *i = raw[at].i;
		if (!i || i->w != i->h || i->w > 32)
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
						is = (value(r - 1, c - 1) * (16 - low) + value(r, c - 1) * low) * (16 - right)
							+ (value(r - 1, c) * (16 - low) + value(r, c) * low) * right;
					is = (is > 6 * 256 ? 3 * is - 12 * 256 : is) >> 8;
					if (got[y][x] != (is <= 1 ? 0 : g_mix(0, 0xffff, is < 15 ? is : 16)))
						return printf("picture %u, %d pixels wide: wrong at %d,%d\n", at, size, x - X, y - Y), 0;
				}
		}
	}
	g_floor = size = 0;
	return n;
}

int main(void)
{
	static const int where[][2] = { { 0, 0 }, { 40, 13 }, { -5, 31 }, { 120, 70 }, { 60, -4 }, { 50, 152 } }; /* cut by strips and edges */
	unsigned long px = 0;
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
	static uint16_t whole[LCD_H][LCD_W];
	unsigned n = at;
	at = 0;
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
	int large = enlarged(), texts = pieces();
	if (!large || !texts || odd)
		return printf("%s\n", odd ? "an odd number of pixels" : "FAILED"), 1;
	printf("gfx_test: %u pictures, %lu pixels, all equal, %d enlarged; %d texts in two pieces\n", n, px, large, texts);
	return 0;
}
