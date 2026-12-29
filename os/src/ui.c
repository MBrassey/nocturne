/* A02-OS look: themes + common widgets (see main.c for the screens). */
#include <string.h>
#include "ui.h"
#include "bt.h"

const struct theme themes[NTHEMES] = {
	/* colors picked from the pixels of assets/boot.png and assets/wallpaper.png (rec = warning red) */
	{ "Nocturne", RGB(0x18, 0x0a, 0x31), RGB(0x23, 0x10, 0x46), RGB(0xf5, 0xe7, 0xfa), RGB(0xa6, 0x87, 0xd3), RGB(0xa3, 0x5f, 0xe5), RGB(0xa3, 0x5f, 0xe5), RGB(0x0e, 0x06, 0x1c), RGB(0x39, 0x1c, 0x6f), RGB(0xff, 0x5a, 0x8e), RGB(0x05, 0x02, 0x09), RGB(0xc2, 0x90, 0xec) },
	{ "Midnight", RGB(0x10, 0x14, 0x2a), RGB(0x1f, 0x26, 0x46), RGB(0xf2, 0xf4, 0xff), RGB(0x9a, 0xa3, 0xc8), RGB(0x7c, 0x8c, 0xff), RGB(0x7c, 0x8c, 0xff), RGB(0x0b, 0x0e, 0x20), RGB(0x2b, 0x33, 0x58), RGB(0xff, 0x5a, 0x6e), RGB(0x05, 0x06, 0x0d), RGB(0x5f, 0xe0, 0xd8) },
	{ "Sunset", RGB(0x3a, 0x15, 0x30), RGB(0x4c, 0x20, 0x40), RGB(0xff, 0xf1, 0xea), RGB(0xd3, 0xa3, 0xae), RGB(0xff, 0x8a, 0x5c), RGB(0xff, 0x8a, 0x5c), RGB(0x2a, 0x0d, 0x18), RGB(0x5e, 0x2d, 0x4c), RGB(0xff, 0x5a, 0x6e), RGB(0x0d, 0x06, 0x10), RGB(0xff, 0x5d, 0x9e) },
	{ "Forest", RGB(0x0d, 0x2a, 0x22), RGB(0x16, 0x39, 0x2f), RGB(0xec, 0xff, 0xf5), RGB(0x8f, 0xbf, 0xa9), RGB(0x4f, 0xd8, 0x9a), RGB(0x4f, 0xd8, 0x9a), RGB(0x04, 0x15, 0x0e), RGB(0x20, 0x49, 0x3c), RGB(0xff, 0x7a, 0x5c), RGB(0x03, 0x0a, 0x08), RGB(0xc6, 0xec, 0x6a) },
	{ "Mono", RGB(0x1c, 0x1c, 0x1e), RGB(0x2c, 0x2c, 0x2f), RGB(0xff, 0xff, 0xff), RGB(0xa6, 0xa6, 0xab), RGB(0xff, 0xff, 0xff), RGB(0xff, 0xff, 0xff), RGB(0x10, 0x10, 0x12), RGB(0x3a, 0x3a, 0x3e), RGB(0xff, 0x5a, 0x5a), RGB(0x00, 0x00, 0x00), RGB(0x8e, 0x8e, 0x93) },
	{ "Paper", RGB(0xf6, 0xf2, 0xea), RGB(0xe6, 0xde, 0xce), RGB(0x1f, 0x1b, 0x16), RGB(0x6a, 0x60, 0x52), RGB(0xb8, 0x43, 0x0a), RGB(0xb8, 0x43, 0x0a), RGB(0xff, 0xf8, 0xee), RGB(0xd6, 0xcc, 0xb9), RGB(0xc2, 0x1f, 0x1f), RGB(0xe9, 0xe1, 0xd1), RGB(0x1f, 0x6f, 0x8b) },
	{ "Neon", RGB(0x1d, 0x0b, 0x34), RGB(0x2e, 0x15, 0x52), RGB(0xf8, 0xef, 0xff), RGB(0xb7, 0x9a, 0xd6), RGB(0xff, 0x4f, 0xd8), RGB(0xff, 0x4f, 0xd8), RGB(0x20, 0x06, 0x2c), RGB(0x3b, 0x1d, 0x63), RGB(0xff, 0x5a, 0x6e), RGB(0x07, 0x02, 0x0f), RGB(0x2e, 0xe6, 0xd6) },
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
	}
	have_custom = on;
}

void ui_custom_done(void) /* the card has no look of its own (any more) */
{
	if (theme_idx == NTHEMES && !have_custom)
		ui_set_theme(0);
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

/* USB/VBUS present: bit16 of 0xc01c0304 (stock power-off and charge code test it). Means nothing until
 * the pin is switched on as an input, bit 7: keys_init() */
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

/* Text in a space w wide. What does not fit fades out at the edge, or scrolls through when moving. */
int ui_scroll;

int ui_text(const struct font *f, int x, int y, int w, const char *s, uint16_t c, int moving)
{
	int tw = g_width(f, s), off = 0, span = tw + 24;
	if (!g_hit(y, f->height + 3))
		return tw > w;
	g_clipx(x, x + w);
	if (tw > w) {
		if (moving)
			off = ui_scroll < 20 ? 0 : (ui_scroll - 20) % (span + 20);
		if (off > span)
			off = 0;
		g_fade(off ? x : -99, x + w);
		if (off)
			g_text(f, x - off + span, y, s, c);
	}
	g_text(f, x - off, y, s, c);
	g_clipx(0, LCD_W);
	return tw > w;
}

void ui_center(int y, const struct font *f, const char *s, uint16_t c)
{
	int w = g_width(f, s);
	ui_text(f, w > LCD_W - 8 ? 4 : (LCD_W - w) / 2, y, LCD_W - 8, s, c, 0);
}

char ui_note[8];

int ui_status(const char *title, uint16_t c)
{
	int x = LCD_W - 25;
	if (!g_hit(0, HDR_H))
		return x;
	battery(x, 4);
	if (bt_state != BT_OFF && bt_state != BT_ERROR)
		g_icon(&s_bt, x -= 14, 3, bt_state == BT_CONNECTED ? T->accent : g_mix(T->bg, T->text, 7));
	if (ui_note[0])
		g_text(&f_body, x -= g_width(&f_body, ui_note) + 3, 2, ui_note, T->accent);
	ui_text(&f_body, 6, 2, x - 10, title, c, 0);
	return x - 4;
}

void ui_message(const char *s)
{
	g_rect(0, 0, LCD_W, HDR_H, T->surface);
	ui_center(2, &f_body, s, T->text);
}

static const char *now;
static void scene_now(void) { ui_message(now); }
void ui_message_now(const char *s)
{
	now = s;
	gfx_paint(scene_now, 0, HDR_H);
}

void ui_hints(const char *left, const char *right)
{
	g_text(&f_body, 6, 144, left, T->dim);
	g_text(&f_body, LCD_W - 6 - g_width(&f_body, right), 144, right, T->dim);
}

void ui_mark(int y) { g_rrect(4, y, LCD_W - 12, 21, 7, T->sel); }

/* icon, name, value; the value keeps its room */
void ui_row(int y, const struct icon *icon, const char *label, const char *meta, int s)
{
	int x = icon ? 27 : 11, mw = g_width(&f_body, meta);
	if (!g_hit(y, 21))
		return;
	if (icon)
		g_icon(icon, 11, y + 4, s ? T->sel_text : T->accent);
	ui_text(&f_body, x, y + 2, (mw ? 111 - mw : 116) - x, label, s ? T->sel_text : T->text, s);
	g_text(&f_body, 112 - mw, y + 2, meta, s ? T->sel_text : T->dim);
}
