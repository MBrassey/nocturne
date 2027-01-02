/* The languages to choose from (Settings, System): each one in its own name and letters. */
#include <string.h>
#include "alarm.h"
#include "app.h"
#include "keys.h"
#include "lang.h"
#include "settings.h"
#include "ui.h"
#include "style.h"

static uint8_t names[NAMES_ROOM] __attribute__((aligned(4))); /* how many there are, and then each of them behind its number (lang.h) */
static int sel, top, used, glide; /* used: the one in use; glide: the highlight is still that far from its row */

static const char *name(int i)
{
	const char *s = (const char *)names + 2;
	while (i--)
		s += strlen(s) + 2;
	return s;
}

static int row_of(int language)
{
	int i = names[0] - 1;
	while (i && name(i)[-1] != language)
		i--;
	return i;
}

static int row_y(int i) { return ROW_Y0 + (i - top) * ROW_H; }
static void draw_rows(void) { app_draw(ROW_Y0 - GLOW, LCD_H); }

static void scene(void)
{
	static const struct icon none; /* keeps the place for the sign */
	style_waves();
	ui_status("Language", T->dim);
	ui_mark(row_y(sel) - glide);
	for (int i = top; i < names[0] && i < top + ROWS; i++)
		if (g_hit(row_y(i), 21))
			ui_row(row_y(i), i == used ? &s_check : &none, name(i), "", i == sel);
	scroll_bar(top, ROWS, names[0]);
}

static void move(int d)
{
	int was = sel, above = top;
	sel = (sel + d + names[0]) % names[0];
	top = sel < top ? sel : sel >= top + ROWS ? sel - ROWS + 1 : top;
	glide = top == above && sel == was + d ? d * 15 : 0;
	draw_rows();
}

static void choose(void)
{
	int usual = !((set.clock ^ AM_PM_IN >> set.language) & CLOCK_12H); /* else somebody wanted the time told in the other way: that stays */
	used = sel;
	set.language = (uint8_t)name(sel)[-1];
	if (usual)
		set.clock = (uint8_t)((set.clock & ~CLOCK_12H) | (AM_PM_IN >> set.language & 1));
	speak();
	app_draw(0, LCD_H);
}

static int key(int k)
{
	switch (k) {
	case KEY_MENU: move(-1); break;
	case KEY_DOWN: move(1); break;
	case KEY_PLAY:
	case KEY_NEXT: choose(); break;
	case KEY_BACK:
	case KEY_PREV: return 0;
	}
	return 1;
}

static void tick(void)
{
	static uint32_t t;
	if (glide && clock_ms() - t >= 10) {
		t = clock_ms();
		glide /= 2;
		draw_rows();
	}
}

static int open(void)
{
	if (!lang_block(0, 0, names, sizeof(names)))
		memcpy(names, "\1\0English", 10);
	used = row_of(set.language);
	if (name(used)[-1] != set.language) /* one that this version does not have: the player speaks English */
		used = row_of(ENGLISH);
	sel = used;
	top = sel < ROWS ? 0 : sel - ROWS + 1;
	return 1;
}

APP_HEAD app_lang = { APP_MAGIC, open, scene, key, tick, 0, 0, 0, 0 };
