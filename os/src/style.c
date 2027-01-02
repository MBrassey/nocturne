/* See style.h. */
#include <stddef.h>
#include <string.h>
#include "style.h"
#include "player.h"
#include "library.h"
#include "covers.h"
#include "settings.h"
#include "app.h"
#include "ui.h"
#include "kept.h"
#include "fs.h"
#include "lcd.h"
#include "load.h"
#include "nand.h"
#include "codec.h"

char os_name[16];
static FIL wall;
int have_wall;
uint32_t bmp_off;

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
	uint8_t row[LCD_W * 3];
	uint16_t *p;
	UINT br;
	for (int y = LCD_H - 1; y >= 0; y--) { /* stored bottom row first: read forwards */
		if (!(p = g_line(y)))
			continue;
		uint32_t at = bmp_off + (uint32_t)(LCD_H - 1 - y) * sizeof(row);
		if ((f_tell(f) != at && f_lseek(f, at) != FR_OK) || f_read(f, row, sizeof(row), &br) != FR_OK || br != sizeof(row))
			return 0;
		for (int x = 0; x < LCD_W; x++) { /* 2048 = a shade of the display. Near enough to one it is that one, else the pixels take turns */
			const uint8_t *c = &row[3 * x];
			uint32_t turn = 410 + 82 * (uint32_t)g_turn(x, y);
			p[x] = (uint16_t)((c[2] * 249u + turn) >> 11 << 11 | (c[1] * 506u + turn) >> 11 << 5 | (c[0] * 249u + turn) >> 11);
		}
	}
	return 1;
}

/* Pictures built into the system (tools/mkart.py), loaded with it at the addresses in link.ld. The startup picture lies in the music
 * buffers and is gone once something plays, and so are the colours that had no room there, which come with the light (AT_LIGHT in hw.h). The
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
__asm__(".section .light.colour,\"a\"\n.balign 2\n.global boot_colour\nboot_colour: .incbin \"art/boot.pal\"\n.previous\n");
#endif
const uint16_t (*boot_more)[BOOT_COLOURS] __attribute__((section(".start.data"))) = 0;
int have_boot_art;
static int have_wall_art;

#define ART_MAGIC 0x31545241
static int art_ok(const void *art, uint32_t size)
{
	const uint32_t *w = art;
	return w[0] == ART_MAGIC && w[1] == sum_until(w + 2, size - 8);
}

AT_START void style_init(void)
{
	static const char ours[] START_TABLE = OS_NAME;
	strcpy(os_name, ours); /* only here: among the constants a name would be translated (lang.h) */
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
	int own = boot_more && theme_idx >= NTHEMES; /* the listener's colours: as bright as the last theme has it, which is grey, from black over the accent to white */
	const uint16_t *colour = theme_idx < BOOT_NEAR ? art_boot.colour[theme_idx] : boot_more ? boot_more[(own ? NTHEMES - 1 : theme_idx) - BOOT_NEAR]
		: art_boot.colour[0];
	for (int y = g_y0; y < g_y1; y++) {
		uint16_t *p = g_line(y);
		for (int x = 0; x < LCD_W; x++) {
			uint16_t c = colour[art_boot.px[y][x]];
			int k = c & 31;
			p[x] = !own ? c : k < 16 ? g_mix(0, T->accent, k) : g_mix(T->accent, 0xffff, k - 15);
		}
	}
}

#define A_ROW     (LCD_W * 2) /* bytes */
#define LAST_ROWS (LCD_H - CODEC_MEM / A_ROW - MORE_BUF / A_ROW - INBUF / A_ROW)
_Static_assert(LAST_ROWS * A_ROW == HELD_MORE && HELD_MORE <= CODEC_MORE, "the last rows");
AT_LIGHT uint16_t *held_row(int y)
{
	static uint8_t *const at[] LIGHT_TABLE = { (uint8_t *)codec_mem, more_buf, song_in, (uint8_t *)codec_more };
	static const uint8_t rows[] LIGHT_TABLE = { CODEC_MEM / A_ROW, MORE_BUF / A_ROW, INBUF / A_ROW, LAST_ROWS };
	int i = 0;
	for (; y >= rows[i]; i++)
		y -= rows[i];
	return (uint16_t *)(void *)at[i] + y * LCD_W;
}

AT_LIGHT void hold_picture(void (*scene)(void))
{
	for (int y = 0; y < LCD_H; y += STRIP_H) {
		g_strip(0, LCD_W, y, STRIP_H);
		scene();
		for (int i = 0; i < STRIP_H; i++)
			memcpy(held_row(y + i), &strip[i * LCD_W], A_ROW);
	}
}

AT_LIGHT uint16_t brighter(uint32_t c, uint32_t light)
{
	uint32_t r = c >> 11, g = c >> 5 & 63, b = c & 31, most = r * 2 > g ? r * 2 : g;
	most = b * 2 > most ? b * 2 : most;
	uint32_t more = light * (most + 24) / 32, white = light * most / 27;
	r += r * more / 80, g += g * more / 80, b += b * more / 80;
	r = r > 31 ? 31 : r, g = g > 63 ? 63 : g, b = b > 31 ? 31 : b;
	return (uint16_t)((r + ((31 - r) * white >> 8)) << 11 | (g + ((63 - g) * white >> 8)) << 5 | (b + ((31 - b) * white >> 8)));
}

/* While covers are made (covers.h), or a program works under Now playing (app.h), something else is where the wallpaper was: then the rows of
 * this strip come from the storage, and the colours are those of the last time. */
#define WALL_ROOM 2048
static const uint8_t *wall_rows(uint8_t *room)
{
	enum { ROW = sizeof(*art_wall.px) };
	_Static_assert(STRIP_H * ROW + 511 <= WALL_ROOM, "a strip, wherever it begins");
	_Static_assert(sizeof(struct wall) == WALL_SECTORS * 512, "and what is looked for behind it");
	const uint8_t *row = art_wall.px[g_y0];
	uint32_t at = (uint32_t)(row - (const uint8_t *)&art_wall), end = at + (uint32_t)(g_y1 - g_y0) * ROW;
#ifdef SIM
	void sim_must(int ok, const char *what); /* sim.c */
	sim_must(cover_part || art_wall.magic == ART_MAGIC, "the wallpaper is drawn, and something else is where it was");
#endif
	if (!cover_part)
		return row;
	if (load_sectors(load_wall + at / 512, (end + 511) / 512 - at / 512, room))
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

int style_own_wall(void) { return have_wall = style_picture(&wall, WALL_FILE); }

int style_wall(void) { return have_wall || own_wall(); }

/* What the lists of a program have behind them: a quiet relative of the artwork, whose memory the program has. Three ribbons of five thin lines each run
 * between two curves. Of these and of how bright the ribbon is there are points here, one every 16 dots, the first 8 dots left of the picture */
void style_waves(void)
{
	static const uint8_t wave[3][3][10] = {
		{ { 92, 95, 99, 107, 117, 118, 112, 103, 92, 84 }, { 114, 113, 111, 113, 121, 126, 124, 117, 108, 100 }, { 5, 7, 7, 5, 5, 8, 11, 12, 10, 8 } },
		{ { 131, 136, 142, 141, 135, 131, 128, 121, 110, 101 }, { 150, 143, 140, 146, 150, 146, 137, 128, 120, 112 }, { 7, 8, 9, 7, 5, 6, 8, 9, 8, 6 } },
		{ { 166, 160, 152, 144, 139, 138, 140, 143, 146, 150 }, { 172, 170, 166, 160, 152, 144, 141, 146, 154, 160 }, { 2, 3, 5, 6, 7, 8, 8, 9, 8, 6 } } };
#ifdef SIM
	char *getenv(const char *name);
	if (getenv("NOART")) /* for tests that look for what lies on it */
		return;
#endif
	struct two { uint32_t rows; } __attribute__((packed, may_alias));
	uint32_t light = (T->accent | (uint32_t)T->accent << 16) & 0x07e0f81f;
	for (int x = g_x0; x < g_x1 && g_y1 > WAVES_Y; x++) {
		uint16_t sum[STRIP_H + 2] = { 0 }, *p = g_line(g_y0) + x; /* the light, from the row above the strip on */
		int before = (16 - (x & 15)) * (16 - (x & 15)), after = (x & 15) * (x & 15);
		for (int i = 0; i < 3; i++) {
			int at[3]; /* in 16ths of a row */
			for (int k = 0; k < 3; k++) {
				const uint8_t *q = &wave[i][k][x >> 4];
				at[k] = (before * q[0] + (512 - before - after) * q[1] + after * q[2]) >> 5;
			}
			if (at[0] > 16 * g_y1 || at[1] < 16 * g_y0 - 16)
				continue;
			int step = (at[1] - at[0]) * 4, y = (at[0] - 16 * g_y0 + 16) * 16;
			uint32_t all = 16 * (uint32_t)at[2], shift = 0xffff * (uint32_t)at[2];
			for (int j = 0; j < 5; j++, y += step)
				if ((uint32_t)y >> 8 <= STRIP_H) /* a line gives its light to the two rows that it lies between, both at once */
					((struct two *)&sum[y >> 8])->rows += all + ((uint32_t)y >> 4 & 15) * shift;
		}
		for (int y = g_y0; y < g_y1; y++, p += LCD_W) {
			uint32_t k = (sum[y - g_y0 + 1] + (uint32_t)g_turn(x, y) * 16) >> 8, c = *p;
			if (!k)
				continue;
			c = (c | c << 16) & 0x07e0f81f;
			c = (((light - c) * (k > 7 ? 7 : k) >> 5) + c) & 0x07e0f81f;
			*p = (uint16_t)(c | c >> 16);
		}
	}
}

void style_backdrop(int home, int ground)
{
	if (home && have_wall && (have_wall = bmp_strip(&wall) || (style_own_wall() && bmp_strip(&wall)))) /* the card may have been started anew */
		return;
	if ((home || ground) && own_wall())
		wall_strip(!home && ground == CALM);
	else {
		g_grad(T->bg, T->bg2);
		if (ground)
			style_waves();
	}
}

/* a line of it, like "accent = #ff8800" or "title = My Player" */
AT_SETTINGS static void style_line(char *ln)
{
	static const char title[] SETTINGS_TABLE = "title", key[][12] SETTINGS_TABLE = { "background", "background2", "panel", "text", "dim", "accent", "accent2", "accent text" };
#define TO(x) offsetof(struct theme, x)
	static const uint8_t to[] SETTINGS_TABLE = { TO(bg), TO(bg2), TO(surface), TO(text), TO(dim), TO(accent), TO(glow), TO(sel_text) };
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
	if (!strcmp(ln, title) && *v) {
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
	for (unsigned i = 0; n == 6 && i < sizeof(to); i++)
		if (!strcmp(ln, key[i])) {
			*(uint16_t *)(void *)((char *)&custom_theme + to[i]) = RGB(c >> 16 & 255, c >> 8 & 255, c & 255);
			if (!i)
				custom_theme.bg2 = custom_theme.bg; /* the same all over, if no second one follows */
			custom_theme.sel = custom_theme.accent;
			have_custom = 1;
		}
}

AT_SETTINGS static __attribute__((noinline)) void theme_read(FIL *f)
{
	UINT br;
	char ln[80], c;
	custom_theme = themes[0]; /* it only needs the colors that it changes */
	custom_theme.name = custom_name;
	for (unsigned i = 0, n = 0, more = 1; more; i++) {
		more = i < 2000 && f_read(f, &c, 1, &br) == FR_OK && br;
		if (more && c != '\n') {
			if (n < sizeof(ln) - 1)
				ln[n++] = c;
			continue;
		}
		ln[n] = 0;
		n = 0;
		style_line(ln);
	}
	/* What has no name there, and a second color that was left out, follow from the others as in the nine themes */
	custom_theme.line = g_mix(custom_theme.surface, custom_theme.accent, 3);
	if (custom_theme.glow == themes[0].glow)
		custom_theme.glow = g_mix(custom_theme.accent, custom_theme.text, 7);
	if ((custom_theme.bg >> 5 & 63) > (custom_theme.text >> 5 & 63)) /* on paper a warning is darker, too */
		custom_theme.rec = g_mix(custom_theme.rec, custom_theme.text, 5);
}

/* ---------- a wallpaper from a photo ---------- */

static const char wall_file[] SETTINGS_TABLE = WALL_FILE, wall_new[] SETTINGS_TABLE = WALL_NEW, wall_before[] SETTINGS_TABLE = WALL_BEFORE;

/* `from` gets the name `to`, and what had that is gone. If the power goes in the midst of it, doing it again does the rest: there may be both names
 * then, for the same file, and only the name goes. Deleting one of the two would give away the room that the other one needs */
AT_SETTINGS static FRESULT take_place(const char *from, const char *to)
{
	FIL a, b;
	FRESULT r = f_open(&a, from, FA_READ), there = f_open(&b, to, FA_READ);
	player_fill();
	if (r != FR_OK)
		return r;
	if (there == FR_OK) {
		if (a.obj.sclust == b.obj.sclust)
			return f_forget(from);
		f_unlink(to);
		player_fill();
	}
	return f_rename(from, to);
}

/* Is this one from a photo, and all of it there? Then it has the number of that where others have zeros, and its pixels begin at the second sector */
AT_SETTINGS static int from_photo(const char *path)
{
	FIL f;
	uint32_t photo = 0;
	UINT n;
	return bmp_open(&f, path, LCD_W, LCD_H) && bmp_off == 512 && f_lseek(&f, 6) == FR_OK && f_read(&f, &photo, 4, &n) == FR_OK && photo;
}

AT_SETTINGS int style_take_wall(int store)
{
	const int at = PATH_ON(store);
	if (!can_write(store) || !from_photo(wall_new + at))
		return 0;
	FRESULT r = from_photo(wall_file + at) ? FR_OK : take_place(wall_file + at, wall_before + at); /* one from a computer: the last of them is kept */
	return (r == FR_OK || r == FR_NO_FILE) && take_place(wall_new + at, wall_file + at) == FR_OK;
}

AT_SETTINGS void style_drop_wall(int store)
{
	const int at = PATH_ON(store);
	take_place(wall_file + at, wall_new + at); /* if the power goes now, the next start puts it back */
	player_fill();
	f_rename(wall_before + at, wall_file + at);
	player_fill();
	f_unlink(wall_new + at);
}

AT_SETTINGS void style_load(void)
{
	static const char theme[] SETTINGS_TABLE = "1:/Style/theme.txt", ours[] SETTINGS_TABLE = OS_NAME;
	FIL f;
	int is_read = 0;
	have_custom = 0;
	strcpy(os_name, ours);
	for (int store = CARD; store < STORES; store++) {
		FRESULT is = HAS(store) ? f_open(&f, theme + PATH_ON(store), FA_READ) : FR_NO_PATH;
		if (is == FR_OK && !is_read++)
			theme_read(&f);
		player_fill();
		if (is != FR_NO_PATH) /* there is a folder Style */
			style_take_wall(store);
		player_fill();
	}
	style_own_wall();
	ui_custom_done();
}
