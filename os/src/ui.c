/* The look: themes, rows, bars and text (the screens are in shell/). */
#include <string.h>
#include "ui.h"
#include "lang.h"
#include "bt.h"
#include "kept.h"
#include "alarm.h"
#include "tapes.h"
#ifdef SIM
void sim_must(int ok, const char *what);
void sim_note(const char *s);
#define MORE
#else
#define MORE __attribute__((noinline, section(".more.ui"))) /* what no line of a list needs: in the slower memory there is room (link.ld) */
#endif

THEMES themes[NTHEMES] = { /* name, bg, surface, text, dim, accent, sel, sel_text, line, rec, bg2, glow */
	{ "Teal", RGB(0x00, 0x08, 0x10), RGB(0x00, 0x20, 0x39), RGB(0xe2, 0xf5, 0xf5), RGB(0x67, 0xac, 0xb0), RGB(0x1f, 0xe5, 0xdb), RGB(0x1f, 0xe5, 0xdb), RGB(0x00, 0x13, 0x17), RGB(0x00, 0x3c, 0x5a), RGB(0xff, 0x5a, 0x78), RGB(0x00, 0x04, 0x08), RGB(0x9f, 0xef, 0xfb) },
	{ "Blue", RGB(0x00, 0x04, 0x18), RGB(0x00, 0x18, 0x4a), RGB(0xe7, 0xef, 0xfb), RGB(0x74, 0x9e, 0xd6), RGB(0x45, 0x9c, 0xff), RGB(0x45, 0x9c, 0xff), RGB(0x03, 0x0a, 0x1c), RGB(0x10, 0x30, 0x73), RGB(0xff, 0x5a, 0x78), RGB(0x00, 0x00, 0x08), RGB(0x83, 0xc0, 0xff) },
	{ "Purple", RGB(0x08, 0x04, 0x18), RGB(0x23, 0x10, 0x46), RGB(0xf5, 0xe7, 0xfa), RGB(0xa6, 0x87, 0xd3), RGB(0xa3, 0x5f, 0xe5), RGB(0xa3, 0x5f, 0xe5), RGB(0x00, 0x00, 0x08), RGB(0x39, 0x1c, 0x6f), RGB(0xff, 0x54, 0x8e), RGB(0x05, 0x02, 0x09), RGB(0xc2, 0x90, 0xec) },
	{ "Pink", RGB(0x10, 0x00, 0x08), RGB(0x39, 0x0c, 0x29), RGB(0xfa, 0xe9, 0xf2), RGB(0xd0, 0x82, 0xac), RGB(0xff, 0x55, 0xb4), RGB(0xff, 0x55, 0xb4), RGB(0x1c, 0x04, 0x10), RGB(0x5a, 0x14, 0x41), RGB(0xff, 0x5a, 0x3c), RGB(0x08, 0x00, 0x08), RGB(0xff, 0x9b, 0xcb) },
	{ "Red", RGB(0x18, 0x00, 0x00), RGB(0x39, 0x08, 0x10), RGB(0xfb, 0xea, 0xe8), RGB(0xd0, 0x83, 0x85), RGB(0xff, 0x46, 0x4e), RGB(0xff, 0x46, 0x4e), RGB(0x1a, 0x03, 0x04), RGB(0x62, 0x10, 0x18), RGB(0xff, 0xc2, 0x3a), RGB(0x08, 0x00, 0x00), RGB(0xff, 0x95, 0x92) },
	{ "Orange", RGB(0x10, 0x04, 0x00), RGB(0x39, 0x18, 0x08), RGB(0xf9, 0xee, 0xe4), RGB(0xc9, 0x94, 0x71), RGB(0xff, 0x8a, 0x2b), RGB(0xff, 0x8a, 0x2b), RGB(0x1d, 0x09, 0x01), RGB(0x5a, 0x28, 0x08), RGB(0xff, 0x4a, 0x5a), RGB(0x08, 0x00, 0x00), RGB(0xfe, 0xbb, 0x77) },
	{ "Yellow", RGB(0x10, 0x08, 0x00), RGB(0x39, 0x20, 0x00), RGB(0xf8, 0xf4, 0xe3), RGB(0xbd, 0xa4, 0x71), RGB(0xff, 0xd2, 0x35), RGB(0xff, 0xd2, 0x35), RGB(0x1a, 0x0f, 0x00), RGB(0x4a, 0x34, 0x00), RGB(0xff, 0x5c, 0x4a), RGB(0x08, 0x04, 0x00), RGB(0xfd, 0xeb, 0x93) },
	{ "Green", RGB(0x00, 0x0c, 0x08), RGB(0x00, 0x24, 0x18), RGB(0xe8, 0xf6, 0xec), RGB(0x78, 0xad, 0x8a), RGB(0x45, 0xe0, 0x7c), RGB(0x45, 0xe0, 0x7c), RGB(0x01, 0x14, 0x08), RGB(0x00, 0x40, 0x29), RGB(0xff, 0x5c, 0x5a), RGB(0x00, 0x04, 0x00), RGB(0x9a, 0xef, 0xa6) },
	{ "Grey", RGB(0x08, 0x0c, 0x10), RGB(0x29, 0x28, 0x31), RGB(0xf6, 0xf7, 0xf9), RGB(0x9a, 0x9f, 0xa6), RGB(0xc4, 0xc9, 0xd2), RGB(0xc4, 0xc9, 0xd2), RGB(0x0d, 0x0f, 0x13), RGB(0x39, 0x3c, 0x41), RGB(0xff, 0x5a, 0x5a), RGB(0x08, 0x08, 0x08), RGB(0xe2, 0xe5, 0xea) },
};

const struct theme *T = &themes[0];
int theme_idx, theme_away;

void ui_show(int idx) { T = ui_theme(idx); }

void ui_set_theme(int idx)
{
	theme_idx = idx;
	theme_away = 0;
	ui_show(idx);
}

const char custom_name[] = "Custom";
struct theme custom_theme;
int have_custom;

int ui_nthemes(void) { return NTHEMES + have_custom; }
const struct theme *ui_theme(int i) { return i < NTHEMES ? &themes[i] : &custom_theme; }

void ui_custom_done(void) /* the card has no look of its own (any more) */
{
	if (theme_idx == NTHEMES && !have_custom) {
		ui_set_theme(0);
		theme_away = 1; /* it comes back with the card */
	} else if (theme_away && have_custom) {
		ui_set_theme(NTHEMES);
	}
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

/* 0:06, 12:06, 1:12:06 */
char *time_str(char *s, uint32_t secs)
{
	uint32_t mins = secs / 60;
	int hours = mins >= 60;
	num_str(s, hours ? mins / 60 : mins);
	for (; hours >= 0; hours--) {
		uint32_t v = (hours ? mins : secs) % 60;
		s = strchr(s, 0);
		*s++ = ':';
		*s++ = (char)('0' + v / 10);
		*s++ = (char)('0' + v % 10);
		*s = 0;
	}
	return s;
}

/* The battery's voltage, 10 bits. The levels are those of the original system: the highest one whose value is reached. */
static const uint16_t bat_tab[6] = { 0, 706, 749, 768, 780, 821 };
int battery_now = -2;

uint32_t battery_raw(void)
{
	uint32_t sum = 0;
	for (int i = 0; i < 7; i++)
		sum += REG(0xc0010000 + 0x3c) & 0x3ff;
	return (sum + 3) / 7;
}

/* Either of the two signs the original kernel goes by. (Bit 16 of 0xc01c0304 is not one: that is the slide switch, and
 * always set on players without.) */
int usb_powered(void)
{
	return (REG(0xc0010028) & 1u << 30) || (REG(0xc0010040) & 0x3ff) > 512;
}

int battery_weak(void)
{
	uint32_t v = battery_raw();
	return v < bat_tab[2] && v > 500 && !usb_powered(); /* less, and the player would not run: nobody has measured yet */
}

int battery_look(void)
{
	static uint32_t t;
	int l = 5, was = battery_now;
	if (was >= 0 && clock_ms() - t < 1000)
		return 0;
	t = clock_ms();
	uint32_t v = battery_raw();
	while (l > 0 && v < bat_tab[l])
		l--;
	if (was >= 0 && l > was >> 1 && v < bat_tab[l] + 8u) /* up only when clearly above, so that it does not flicker */
		l--;
	battery_now = l * 2 + usb_powered();
	return battery_now != was;
}

/* It is filled with light, and the slanted front of that is as bright as words. When little is left it is red, and with nothing left there is a
 * mark in it instead. While it charges a lightning lies on it, and once it is charged all of it shines */
static void battery(int x, int y)
{
	static const uint8_t wide[2][6] = { { 0, 3, 5, 8, 11, 14 }, { 0, 3, 5, 11, 13 } }; /* the lightning hides what is in the middle */
	int l = battery_now >> 1, usb = battery_now & 1, n = wide[usb][l], low = l < 2 && !usb, full = usb && l == 5;
	uint16_t c = low ? T->rec : T->accent, line = low || full ? c : g_mix(T->bg, g_mix(c, T->text, 8), 8);
	g_rect(x + 18, y + 3, 2, 4, line);
	g_lit(x, y, 18, 10, 3, line, full ? 2 : 3);
	if (full)
		return;
	g_rrect(x + 1, y + 1, 16, 8, 2, T->bg);
	for (int j = 0; n && j < 6; j++)
		for (int i = 0, end = n + (n < 14 ? 1 - j / 2 : 0); i < end; i++)
			g_rect(x + 2 + i, y + 2 + j, 1, 1, usb ? c : i > end - 2 ? T->text : g_mix(T->bg, c, 7 + 8 * i / n));
	if (usb) {
		for (int i = 0; i < 4; i++)
			g_icon(&s_bolt, x + 3 + (i & 1 ? i - 2 : 0), y - 1 + (i & 1 ? 0 : i - 1), T->bg);
		g_icon(&s_bolt, x + 3, y - 1, T->text);
	} else if (!l) {
		g_rect(x + 8, y + 2, 2, 4, line);
		g_rect(x + 8, y + 7, 2, 1, line);
	}
}

/* Text in a space w wide. What does not fit fades out at the edge, or scrolls through when moving. */
int ui_scroll;

int ui_text(const struct font *f, int x, int y, int w, const char *s, uint16_t c, int moving)
{
#ifdef SIM
	sim_fit(f, s, w, moving);
#endif
	s = tr(s); /* once for all that follows */
	int tw = g_width(f, s), off = 0, span = tw + 24, left = g_leftward(s), at = x;
	if (!g_hit(y - 3, f->height + 6))
		return tw > w;
	g_clipx(x, x + w);
	if (tw > w) {
		if (moving)
			off = ui_scroll < UI_REST ? 0 : (ui_scroll - UI_REST) % (span + UI_REST);
		if (off > span)
			off = 0;
		g_fade(off || left ? x : -99, off || !left ? x + w : -99, w / 8 + 1);
		if (left) { /* begins at the right edge, and moves to the right */
			at += w - tw;
			off = -off;
			span = -span;
		}
		if (off)
			g_text(f, at - off + span, y, s, c);
	}
	g_text(f, at - off, y, s, c);
	g_clipx(0, LCD_W);
	return tw > w;
}

int ui_middle(int y, const struct font *f, const char *s, uint16_t c, int moving)
{
	int w = g_width(f, s);
	return ui_text(f, w > LCD_W - 8 ? 4 : (LCD_W - w) / 2, y, LCD_W - 8, s, c, moving);
}
void ui_center(int y, const struct font *f, const char *s, uint16_t c) { ui_middle(y, f, s, c, 0); }

static int ends(const char *e) { return *e == ' ' && strchr(".?;", e[-1]); } /* a sentence, with others behind it; Greek asks with a ; */

/* May a line end here, in front of this letter? Chinese, Japanese and Korean lines end anywhere, but not before a comma or a period. Thai has no
 * spaces between its words either: five of its vowels only stand where a syllable begins. */
MORE int ui_ends(const char *s)
{
	const uint8_t *p = (const uint8_t *)s;
	if (strchr(" -_/", p[-1]))
		return 1;
	if (*p == 0xe0)
		return p[1] == 0xb9 && p[2] < 0x85;
	if (*p == 0xee || *p == 0xef || (*p == 0xe3 && p[1] == 0x80)) /* our own signs (gfx.h), and such commas */
		return 0;
	return *p >= 0xe3 || ((p[-1] & 0xc0) == 0x80 && (p[-2] & 0xc0) == 0x80 && p[-3] >= 0xe3 && p[-3] != 0xee);
}

/* A text in lines of w pixels at the most, the first of them at y; c < 0: they are only counted. Returns how many there are. Each sentence
 * begins a new one. */
static MORE int fold(int y, const char *s, int w, int c)
{
	int n = 0;
	for (; *s; n++) {
		const char *e = s, *cut = s;
		do {
			do
				e++;
			while (*e && *e != ' ' && (e[-1] == ' ' || !ui_ends(e)));
			if (cut > s && g_part(&f_body, s, e) > w)
				break;
			cut = e;
		} while (*e && !ends(e));
		if (c >= 0) {
			char b[136];
			size_t k = (size_t)(cut - s);
#ifdef SIM
			sim_must(k < sizeof(b) && g_part(&f_body, s, cut) <= LCD_W - 8, s);
			sim_line(b, 1); /* the place of the whole text is measured: FIT_LINES() */
#endif
			memcpy(b, s, k);
			b[k] = 0;
			ui_center(y + 16 * n, &f_body, b, (uint16_t)c);
		}
		s = cut + (*cut == ' ');
	}
	return n;
}

/* A sentence of our own, or two, in the middle of the page, over as many lines as it takes, and all of these about as long: no word is
 * left alone in the last one. y: the first line; c < 0: they are only counted */
MORE int ui_lines(int y, const char *s, int c)
{
	s = tr(s);
	int n = fold(0, s, LCD_W - 8, -1), w = g_width(&f_body, s) / (n + !n);
	if (c < 0 || !g_hit(y, 16 * n))
		return n;
#ifdef SIM
	sim_note(s); /* as a whole, too */
#endif
	while (fold(0, s, w, -1) > n)
		w += 2;
	return fold(y, s, w, c);
}

/* What a page is about: a sign with its middle at y, a name, and a sentence */
MORE int ui_page(int y, const struct icon *sign, const char *name, const char *text)
{
	g_sign(sign, (LCD_W - sign->w) / 2, y - sign->h / 2, T->accent);
	FIT_LINES(text, y > 70 ? 2 : 3);
	ui_lines(y + 37, text, T->dim);
	return ui_middle(y + 19, &f_bold, name, T->text, 1);
}

/* Below a list of n rows: what is to be said of the chosen one, if anything, down to the edge of the display, or to the last line, which has what
 * Play and Next do with it (0: the same as everywhere). Where there is no room for two sentences, the first goes: the second says what to do. With one
 * or two rows there is room for the sign of what they are about, too. With three or four of them there may be room for a picture of the chosen one:
 * returns where its middle is. 0 = the sentence needs the room */
MORE int ui_below(int n, const struct icon *sign, const char *text, const char *play, const char *next)
{
	int top = ROW_Y0 + n * ROW_H, end = play || next ? KEY_Y - 1 : LCD_H - 2, y = end, low = n < 4 ? LCD_H - 34 : LCD_H - 18; /* two lines begin there, or one */
	if (play)
		ui_button(next ? 3 : 0, KEY_Y, &k_play, play);
	if (next)
		ui_button(play ? -3 : 0, KEY_Y, &k_next, next);
	if (play && next) {
		FIT_BOTH(&f_body, play, next, 78);
	}
	FIT_LINES(text, (end - (top > SAY_Y ? top : SAY_Y)) / 16);
	text = tr(text);
	while (*text && ((y = end - 16 * ui_lines(0, text, -1)) < top || y < SAY_Y)) {
		do
			text++;
		while (*text && !ends(text));
		text += *text == ' ';
	}
	if (*text)
		ui_lines(y, text, T->dim);
	else
		low = y = n == 3 ? low : end; /* the picture stays where it is for the others of these three. Four have no words, or hardly ever */
	if (sign && n < 3)
		g_sign(sign, (LCD_W - sign->w) / 2, (*text ? 88 : (top + end) / 2) - sign->h / 2, T->accent);
	return y < low || n > 4 ? 0 : (top + low) / 2;
}

char ui_note[16];
const char *ui_says;
int ui_free;
static uint8_t named;

int ui_status(const char *title, uint16_t c)
{
	int x = LCD_W - 25, bt, note, dot, less;
	if (!g_hit(0, HDR_H))
		return x;
	if ((ui_free = ui_told()))
		return 0;
	battery(x, 4);
	if (ui_says) {
		if (title)
			g_text(&f_body, 6, 2, ui_says, T->text);
		return x - 4;
	}
	dot = tape_on && title && *title ? 12 : 0; /* the radio is recorded, wherever one is now; its own page says for how long */
	note = alarm_near + (ui_note[0] ? g_width(&f_body, ui_note) + 3 : 0);
	bt = bt_state != BT_OFF && bt_state != BT_ERROR ? 14 : 0;
	less = x - 10 - dot - (title ? g_width(&f_body, title) : 0); /* the room that the title leaves for the two */
	if (less < 0 && !named)
		dot = 0; /* a long word comes first: the name of a month */
	if (less < bt + note && !named)
		bt = 0;
	if (less < bt + note)
		note = 0;
	if (bt)
		g_icon(&s_bt, x -= 14, 3, bt_state == BT_CONNECTED ? T->accent : g_mix(T->bg, T->text, 7));
	if (dot)
		g_rrect(x -= dot, 5, 9, 9, 4, ui_rec());
	if (note) {
		x -= note;
		if (alarm_near)
			g_icon(&s_bell, x, 3, T->accent);
		g_text(&f_body, x + alarm_near, 2, ui_note, T->accent);
	}
	if (title)
		ui_text(&f_body, 6, 2, x - 10, title, c, 0);
	return x - 4;
}

int ui_names(const char *name, uint16_t c)
{
	named = 1;
	int x = ui_status(name, c);
	named = 0;
	return x;
}

void ui_message(const char *s) { ui_center(2, &f_body, s, T->text); }

static const char *now;
static void scene_now(void)
{
	g_grad(T->bg, T->bg2);
	ui_message(now);
}
void ui_message_now(const char *s)
{
	now = s;
	gfx_paint(scene_now, 0, HDR_H);
}

/* What a button does: the sign that is printed on it (k_back to k_menu) in a ring, 17 x 17 pixels, and then the word, or 0. Without a sign
 * it is the red disc for recording. x < 0: so far from the right edge it ends; 0: it stands in the middle. */
int ui_button(int x, int y, const struct icon *sign, const char *word)
{
	int room = LCD_W - 17 - (word ? 3 + g_width(&f_body, word) : 0);
	if (word) {
		FIT(&f_body, word, LCD_W - 24);
	}
	if (x <= 0)
		x = x ? x + room : room / 2;
	if (sign) {
		g_icon(&k_ring, x, y, T->accent);
		g_icon(sign, x + 8 - sign->w / 2, y + 8 - sign->h / 2, T->text);
	} else {
		g_lit(x, y, 17, 17, 8, ui_rec(), 2);
		g_rrect(x + 5, y + 5, 7, 7, 3, 0xffff);
	}
	return word ? g_text(&f_body, x + 20, y + 1, word, T->text) : x + 17;
}

/* The light in which the chosen thing lies, and its shine around it: before the words in it and beside it. Whoever moves it draws GLOW
 * pixels more on every side. */
uint16_t ui_ink;
void ui_lit(int x, int y, int w, int h, int r, uint16_t c)
{
	int glass = GLASS < 100 && h > 26;
	ui_ink = glass ? ON_GLASS : T->sel_text;
	g_lit(x, y, w, h, r, c, glass ? G_GLASS(GLASS) : 2);
}

void ui_light(int x, int y, int w, int h)
{
	ui_lit(x, y, w, h, h > 26 ? 12 : h, T->sel);
}

/* Rows have the same edges as tiles, 3 and 125, and their contents begin and end 8 pixels further in. */
uint8_t ui_ways;
void ui_mark(int y)
{
	ui_ways = 1;
	ui_light(3, y, 122, 21);
}

/* icon, name, value; the value keeps its room */
int ui_runs;
void ui_row(int y, const struct icon *icon, const char *label, const char *meta, int s)
{
	int x = icon ? 27 : 11, mw = g_width(&f_body, meta);
	if (!g_hit(y, 21))
		return;
	if (icon)
		g_icon(icon, 11, y + 4, s ? T->sel_text : icon == &s_bin ? T->rec : T->accent);
	FIT_BOTH(&f_body, label, meta, 115 - x);
	int runs = ui_text(&f_body, x, y + 2, (mw ? 115 - mw : 121) - x, label, s ? T->sel_text : T->text, s);
	if (s)
		ui_runs = runs ? y : 0;
	g_text(&f_body, 117 - mw, y + 2, meta, s ? T->sel_text : T->dim);
}
