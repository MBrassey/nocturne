/* See style.h. */
#include <string.h>
#include "style.h"
#include "player.h"
#include "library.h"
#include "covers.h"
#include "settings.h"
#include "app.h"
#include "ui.h"
#include "kept.h"
#include "lcd.h"
#include "load.h"
#include "nand.h"

char os_name[16] = OS_NAME;
static FIL wall;
int have_wall;
uint32_t bmp_off;
uint8_t bmp_row[LCD_W * 3];

int bmp_open(FIL *f, const char *path, int w, int hgt) /* 24-bit, uncompressed */
{
	uint8_t h[54];
	UINT br;
	if (f_open(f, path, FA_READ) != FR_OK)
		return 0;
	if (f_read(f, h, 54, &br) == FR_OK && br == 54 && h[0] == 'B' && h[1] == 'M' && h[18] == w && !h[19] &&
	    h[22] == hgt && !h[23] && !h[25] && h[28] == 24 && !h[30]) {
		bmp_off = h[10] | (uint32_t)h[11] << 8;
		if (f_size(f) >= bmp_off + (uint32_t)(3 * w * hgt)) /* all there */
			return 1;
	}
	f_close(f);
	return 0;
}

int bmp_strip(FIL *f)
{
	uint16_t *p;
	UINT br;
	for (int y = LCD_H - 1; y >= 0; y--) { /* stored bottom row first: read forwards */
		if (!(p = g_line(y)))
			continue;
		uint32_t at = bmp_off + (uint32_t)(LCD_H - 1 - y) * sizeof(bmp_row);
		if ((f_tell(f) != at && f_lseek(f, at) != FR_OK) || f_read(f, bmp_row, sizeof(bmp_row), &br) != FR_OK || br != sizeof(bmp_row))
			return 0;
		for (int x = 0; x < LCD_W; x++)
			p[x] = RGB(bmp_row[3 * x + 2], bmp_row[3 * x + 1], bmp_row[3 * x]);
	}
	return 1;
}

/* Pictures built into the system (tools/mkart.py), loaded with it at the addresses in link.ld. The startup picture lies in the music
 * buffers and is gone once something plays, and so are the colours that had no room there, which lie with the code of the start. The
 * player's boot area has the same picture (startup.h). */
struct art { uint32_t magic, sum; uint8_t px[LCD_H][LCD_W]; uint16_t colour[BOOT_NEAR][BOOT_COLOURS]; }; /* RGB565 */
#define LOW 5 /* numbers of the wallpaper that are so dark that they need no other colours where words lie on it: there they have that of the one before */
struct wall {
	uint32_t magic, sum;
	uint16_t colour[NTHEMES][16];     /* RGB565, for each theme */
	uint8_t mix[16];                  /* the same for colours of one's own: 0 is the second background, 16 the accent */
	uint8_t px[LCD_H][LCD_W / 2];     /* two pixels a byte, the left one low */
	uint16_t calm[NTHEMES][16 - LOW]; /* the colours of all others there */
};
#ifdef SIM
extern struct art art_boot;
extern struct wall art_wall;
#else
extern const struct art art_boot;   /* link.ld */
extern const struct wall art_wall;
__asm__(".section .start.colour,\"a\"\n.balign 2\n.global boot_colour\nboot_colour: .incbin \"art/boot.pal\"\n.previous\n");
#endif
extern const uint16_t boot_colour[NTHEMES - BOOT_NEAR][BOOT_COLOURS];
int have_boot_art;
static int have_wall_art;

static int art_ok(const void *art, uint32_t size)
{
	const uint32_t *w = art;
	return w[0] == 0x31545241 && w[1] == sum_until(w + 2, size - 8);
}

AT_START void style_init(void)
{
	uint32_t four[4];
	for (int i = 0; i < 4; i++)
		four[i] = REG(KEPT_AT(i));
	ui_set_theme((int)kept_theme(four)); /* all other settings come with the first storage */
	have_boot_art = art_ok(&art_boot, sizeof(art_boot));
	style_art();
}

void style_art(void) { have_wall_art = art_ok(&art_wall, sizeof(art_wall)); }

AT_START void boot_strip(void)
{
	const uint16_t *colour = theme_idx < BOOT_NEAR ? art_boot.colour[theme_idx] : boot_colour[theme_idx - BOOT_NEAR];
	for (int y = g_y0; y < g_y1; y++) {
		uint16_t *p = g_line(y);
		for (int x = 0; x < LCD_W; x++)
			p[x] = colour[art_boot.px[y][x]];
	}
}

/* While covers are made (covers.h), or a program works under Now playing (app.h), something else is where the wallpaper was: then the rows of
 * this strip come from the firmware image, and the colours are those of the last time. */
#define WALL_ROOM 2048
static const uint8_t *wall_rows(uint8_t *room)
{
	enum { ROW = sizeof(*art_wall.px) };
	_Static_assert(STRIP_H * ROW + 511 <= WALL_ROOM, "a strip, wherever it begins");
	const uint8_t *row = art_wall.px[g_y0];
	uint32_t at = (uint32_t)(row - (const uint8_t *)&art_wall), end = at + (uint32_t)(g_y1 - g_y0) * ROW;
	if (!cover_part)
		return row;
	if (nand_system(load_wall + at / 512, (end + 511) / 512 - at / 512, room))
		memset(room, 0, WALL_ROOM);
	return room + at % 512;
}

static void wall_strip(int calm)
{
	static uint16_t both[2][16];
	uint8_t room[WALL_ROOM];
	const uint8_t *row = wall_rows(room);
	uint16_t *p, *pal = both[calm];
	unsigned t = ((uintptr_t)T - (uintptr_t)themes) / sizeof(*T);
	for (int c = 0; c < 2 && !cover_part; c++) {
		for (int i = 0; i < 16; i++)
			both[c][i] = t < NTHEMES ? art_wall.colour[t][i - (c && i)] : g_mix(T->bg2, T->accent, (art_wall.mix[i] + c) >> c);
		if (c && t < NTHEMES)
			memcpy(both[c] + LOW, art_wall.calm[t], sizeof(art_wall.calm[t]));
	}
	for (int y = g_y0; y < g_y1; y++, row += LCD_W / 2) {
		p = g_line(y);
		for (int x = g_x0 / 2; x < (g_x1 + 1) / 2; x++) {
			uint32_t b = row[x];
			p[2 * x] = pal[b & 15];
			p[2 * x + 1] = pal[b >> 4];
		}
	}
}

static int own_wall(void) { return have_wall_art; }

/* a picture as large as the screen: the card's, or the one on the player's own storage. path begins with 1: */
int style_picture(FIL *f, const char *path)
{
	return (HAS(CARD) && bmp_open(f, path + 2, LCD_W, LCD_H)) || (HAS(OWN) && bmp_open(f, path, LCD_W, LCD_H));
}

static int wall_open(void) { return style_picture(&wall, "1:/Style/wallpaper.bmp"); }

int style_wall(void) { return have_wall || own_wall(); }

void style_backdrop(int home, int ground)
{
	if (home && have_wall && (have_wall = bmp_strip(&wall) || (wall_open() && bmp_strip(&wall)))) /* the card may have been started anew */
		return;
	if ((home || ground) && own_wall())
		wall_strip(!home && ground == CALM);
	else
		g_grad(T->bg, T->bg2);
}

/* a line of theme.txt, like "accent = #ff8800" or "title = My Player" */
static void style_line(char *ln)
{
	static const char *const key[] = { "background", "background2", "panel", "text", "dim", "accent", "accent2", "accent text" };
	uint16_t *const dst[] = { &custom_theme.bg, &custom_theme.bg2, &custom_theme.surface, &custom_theme.text, &custom_theme.dim,
		&custom_theme.accent, &custom_theme.glow, &custom_theme.sel_text };
	while (*ln && (signed char)*ln <= ' ') /* spaces, and the mark some editors put at the start of a file */
		ln++;
	char *v = strchr(ln, '=');
	if (!v)
		return;
	char *e = v++;
	while (e > ln && e[-1] <= ' ')
		e--;
	*e = 0;
	while (*v == ' ' || *v == '\t')
		v++;
	for (e = v + strlen(v); e > v && (uint8_t)e[-1] <= ' ';)
		*--e = 0;
	if (!strcmp(ln, "title") && *v) {
		int n = sizeof(os_name) - 1;
		strncpy(os_name, v, sizeof(os_name) - 1);
		while (strlen(v) > (size_t)n && (v[n] & 0xc0) == 0x80) /* no half character at the end */
			n--;
		os_name[n] = 0;
		return;
	}
	if (*v == '#')
		v++;
	uint32_t c = 0;
	int n = 0;
	for (; hex_digit(v[n]) >= 0; n++)
		c = c << 4 | (uint32_t)hex_digit(v[n]);
	for (unsigned i = 0; n == 6 && i < sizeof(dst) / sizeof(dst[0]); i++)
		if (!strcmp(ln, key[i])) {
			*dst[i] = RGB(c >> 16 & 255, c >> 8 & 255, c & 255);
			if (!i)
				custom_theme.bg2 = custom_theme.bg; /* the same all over, if no second one follows */
			custom_theme.sel = custom_theme.accent;
			ui_custom(1);
		}
}

void style_load(void)
{
	FIL f;
	UINT br;
	char ln[80], c;
	ui_custom(0);
	strcpy(os_name, OS_NAME);
	have_wall = wall_open();
	player_fill();
	if ((HAS(CARD) && f_open(&f, "/Style/theme.txt", FA_READ) == FR_OK) || (HAS(OWN) && f_open(&f, "1:/Style/theme.txt", FA_READ) == FR_OK)) {
		for (unsigned i = 0, n = 0, more = 1; more; i++) {
			more = i < 2000 && f_read(&f, &c, 1, &br) == FR_OK && br;
			if (more && c != '\n') {
				if (n < sizeof(ln) - 1)
					ln[n++] = c;
				continue;
			}
			ln[n] = 0;
			n = 0;
			style_line(ln);
		}
		f_close(&f);
		player_fill();
	}
	ui_custom_done();
}
