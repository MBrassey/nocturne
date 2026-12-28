/* A02-OS look: themes + common widgets (see main.c for the screens). */
#include <string.h>
#include "ui.h"
#include "bt.h"

const struct theme themes[NTHEMES] = {
	/* colors picked from the pixels of assets/boot.png and assets/wallpaper.png (rec = warning red) */
	{ "Nocturne", RGB(0x18, 0x0a, 0x31), RGB(0x23, 0x10, 0x46), RGB(0xf5, 0xe7, 0xfa), RGB(0xa6, 0x87, 0xd3), RGB(0xa3, 0x5f, 0xe5), RGB(0xa3, 0x5f, 0xe5), RGB(0x0e, 0x06, 0x1c), RGB(0x39, 0x1c, 0x6f), RGB(0xff, 0x5a, 0x8e), RGB(0x05, 0x02, 0x09), RGB(0xc2, 0x90, 0xec) },
	{ "Midnight", RGB(0x10, 0x14, 0x2a), RGB(0x1f, 0x26, 0x46), RGB(0xf2, 0xf4, 0xff), RGB(0x9a, 0xa3, 0xc8), RGB(0x7c, 0x8c, 0xff), RGB(0x7c, 0x8c, 0xff), RGB(0x0b, 0x0e, 0x20), RGB(0x2b, 0x33, 0x58), RGB(0xff, 0x5a, 0x6e), RGB(0x05, 0x06, 0x0d), RGB(0x5f, 0xe0, 0xd8) },
	{ "Sunset", RGB(0x3a, 0x15, 0x30), RGB(0x4c, 0x20, 0x40), RGB(0xff, 0xf1, 0xea), RGB(0xd3, 0xa3, 0xae), RGB(0xff, 0x8a, 0x5c), RGB(0xff, 0x8a, 0x5c), RGB(0x2a, 0x0d, 0x18), RGB(0x5e, 0x2d, 0x4c), RGB(0xff, 0xd2, 0x3d), RGB(0x0d, 0x06, 0x10), RGB(0xff, 0x5d, 0x9e) },
	{ "Forest", RGB(0x0d, 0x2a, 0x22), RGB(0x16, 0x39, 0x2f), RGB(0xec, 0xff, 0xf5), RGB(0x8f, 0xbf, 0xa9), RGB(0x4f, 0xd8, 0x9a), RGB(0x4f, 0xd8, 0x9a), RGB(0x04, 0x15, 0x0e), RGB(0x20, 0x49, 0x3c), RGB(0xff, 0x7a, 0x5c), RGB(0x03, 0x0a, 0x08), RGB(0xc6, 0xec, 0x6a) },
	{ "Mono", RGB(0x1c, 0x1c, 0x1e), RGB(0x2c, 0x2c, 0x2f), RGB(0xff, 0xff, 0xff), RGB(0xa6, 0xa6, 0xab), RGB(0xff, 0xff, 0xff), RGB(0xff, 0xff, 0xff), RGB(0x10, 0x10, 0x12), RGB(0x3a, 0x3a, 0x3e), RGB(0xff, 0x5a, 0x5a), RGB(0x00, 0x00, 0x00), RGB(0x8e, 0x8e, 0x93) },
	{ "Paper", RGB(0xf6, 0xf2, 0xea), RGB(0xe6, 0xde, 0xce), RGB(0x1f, 0x1b, 0x16), RGB(0x6a, 0x60, 0x52), RGB(0xb8, 0x43, 0x0a), RGB(0xb8, 0x43, 0x0a), RGB(0xff, 0xf8, 0xee), RGB(0xd6, 0xcc, 0xb9), RGB(0xc2, 0x1f, 0x1f), RGB(0xe9, 0xe1, 0xd1), RGB(0x1f, 0x6f, 0x8b) },
	{ "Neon", RGB(0x1d, 0x0b, 0x34), RGB(0x2e, 0x15, 0x52), RGB(0xf8, 0xef, 0xff), RGB(0xb7, 0x9a, 0xd6), RGB(0xff, 0x4f, 0xd8), RGB(0xff, 0x4f, 0xd8), RGB(0x20, 0x06, 0x2c), RGB(0x3b, 0x1d, 0x63), RGB(0x2e, 0xe6, 0xd6), RGB(0x07, 0x02, 0x0f), RGB(0x2e, 0xe6, 0xd6) },
};

const struct theme *T = &themes[0];
int theme_idx;

void ui_set_theme(int idx)
{
	theme_idx = idx;
	T = ui_theme(idx);
}

struct theme custom_theme;
static int have_custom;

int ui_nthemes(void) { return NTHEMES + have_custom; }
const struct theme *ui_theme(int i) { return i < NTHEMES ? &themes[i] : &custom_theme; }

void ui_custom(int on)
{
	if (!on) { /* start from the default look: the file only needs the colors it changes */
		custom_theme = themes[0];
		custom_theme.name = "Custom";
		if (theme_idx == NTHEMES)
			ui_set_theme(0);
	}
	have_custom = on;
}

void num_str(char *s, uint32_t v)
{
	char t[12];
	int n = 0;
	do {
		t[n++] = (char)('0' + v % 10);
		v /= 10;
	} while (v);
	for (int i = 0; i < n; i++)
		s[i] = t[n - 1 - i];
	s[n] = 0;
}

void time_str(char *s, uint32_t secs)
{
	char b[12];
	num_str(b, secs / 60);
	size_t n = strlen(b);
	memcpy(s, b, n);
	s[n++] = ':';
	s[n++] = (char)('0' + (secs % 60) / 10);
	s[n++] = (char)('0' + secs % 10);
	s[n] = 0;
}

/* Battery: PMU+0x3c ADC (10-bit). Levels from the stock firmware's table (shared app code,
 * music.ap 0x18da1fa6): level i when the 7-sample average >= tab[i]. Calibration not yet
 * checked against a real voltage: Settings > BATTERY shows the raw value. */
static const uint16_t bat_tab[6] = { 0, 706, 749, 768, 780, 821 };
static int bat_lvl = -1;

uint32_t battery_raw(void)
{
	uint32_t sum = 0;
	for (int i = 0; i < 7; i++)
		sum += REG(0xc0010000 + 0x3c) & 0x3ff;
	return (sum + 3) / 7;
}

int battery_level(void)
{
	uint32_t v = battery_raw();
	int l = 5;
	while (l > 0 && v < bat_tab[l])
		l--;
	/* hysteresis: only step up once clearly above the next threshold */
	if (bat_lvl >= 0 && l > bat_lvl && v < bat_tab[l] + 8u)
		l = bat_lvl;
	bat_lvl = l;
	return l;
}

/* USB/VBUS present: bit16 of 0xc01c0304 (stock power-off and charge code test it) */
int usb_powered(void)
{
	return (REG(0xc01c0304) & 0x10000) != 0;
}

static void battery(int x, int y)
{
	int l = battery_level(), usb = usb_powered();
	uint16_t c = usb ? T->accent : l <= 1 ? T->rec : T->text;
	g_rrect(x, y, 18, 10, 3, g_mix(T->bg, T->text, 7));
	g_rrect(x + 1, y + 1, 16, 8, 2, T->bg);
	g_rrect(x + 2, y + 2, 14 * l / 5, 6, 1, c);
	g_rect(x + 18, y + 3, 2, 4, g_mix(T->bg, T->text, 7));
}

void ui_status(const char *title)
{
	int bt = bt_state != BT_OFF && bt_state != BT_ERROR;
	g_clipx(0, LCD_W - (bt ? 42 : 29));
	g_text(&f_body, 6, 2, title, T->dim);
	g_clipx(0, LCD_W);
	if (bt)
		g_icon(&s_bt, LCD_W - 39, 3, bt_state == BT_CONNECTED ? T->accent : g_mix(T->bg, T->text, 7));
	battery(LCD_W - 25, 4);
}

/* ---- immediate-mode widgets used by the recorder and the power menu ---- */

static int hdr_mode;
static const char *hdr_title;

static void header_scene(void)
{
	g_rect(0, 0, LCD_W, HDR_H, T->bg);
	if (hdr_mode == 2)
		g_rrect(6, 6, 7, 7, 3, T->rec);
	g_text(&f_body, hdr_mode == 2 ? 17 : 6, 2, hdr_title, T->accent);
	battery(LCD_W - 25, 4);
}

void ui_header(const char *title, int playing)
{
	(void)playing;
	hdr_title = title;
	hdr_mode = 0;
	gfx_paint(header_scene, 0, HDR_H);
}

void ui_rec_header(const char *title, int on)
{
	hdr_title = title;
	hdr_mode = on ? 2 : 1;
	gfx_paint(header_scene, 0, HDR_H);
}

void ui_battery_refresh(void) { }

void ui_hints(const char *left, const char *right)
{
	gfx_open(LCD_H - HINT_H, HINT_H);
	g_rect(0, LCD_H - HINT_H, LCD_W, HINT_H, T->bg);
	g_text(&f_body, 6, LCD_H - HINT_H - 2, left, T->dim);
	g_text(&f_body, LCD_W - 6 - g_width(&f_body, right), LCD_H - HINT_H - 2, right, T->dim);
	gfx_close();
}

void ui_body_clear(void)
{
	lcd_rect(0, HDR_H, LCD_W, LCD_H - HDR_H - HINT_H, T->bg);
}

void ui_row(int slot, const struct icon *icon, const char *label, const char *meta, int selected)
{
	int y = ROW_Y0 + slot * ROW_H;
	gfx_open(y, ROW_H);
	g_rect(0, y, LCD_W, ROW_H, T->bg);
	if (selected)
		g_rrect(4, y, LCD_W - 8, ROW_H - 1, 6, T->sel);
	if (icon)
		g_icon(icon, 11, y + 4, selected ? T->sel_text : T->accent);
	g_text(&f_body, icon ? 29 : 11, y + 2, label, selected ? T->sel_text : T->text);
	g_text(&f_body, LCD_W - 11 - g_width(&f_body, meta), y + 2, meta, selected ? T->sel_text : T->dim);
	gfx_close();
}

/* one line of smooth text on the page background */
void ui_line(int y, const struct font *f, const char *s, uint16_t c)
{
	gfx_open(y, 17);
	g_rect(0, y, LCD_W, 17, T->bg);
	g_text(f, (LCD_W - g_width(f, s)) / 2, y, s, c);
	gfx_close();
}
