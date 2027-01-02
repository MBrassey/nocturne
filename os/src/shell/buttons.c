/* What a button does, wherever somebody is. M = up, VOL = down, Next / Prev = right / left, Play = open, Back = back, hold Back = power. */
#include "shell.h"

/* Play on the chosen entry */
static void play_key(void)
{
	ui_scroll = jump_on = 0;
	slide(4); /* seen at once, however long the rest takes */
	slide_step();
	switch (screen) {
	case S_HOME: home_play(); break;
	case S_MORE: more_play(); break;
	case S_MUSIC: music_play(); break;
	case S_BT: phones_play(); break;
	case S_DEV: phone_play(); break;
	case S_OUT: out_play(); break;
	case S_ASK: ask_over(sel); break;
	case S_SETTINGS:
	case S_SONG: choice_play(); break;
	case S_STYLE:
		ui_set_theme(sel);
		draw_screen();
		break;
	}
}

void back(void)
{
	ui_scroll = jump_on = 0;
	if (screen == S_HOME) {
		show_now();
	} else if (screen == S_MUSIC && (browse || !at_top())) {
		music_back();
	} else if (screen == S_ASK) {
		ask_over(0);
	} else if (screen == S_DEV) {
		go(S_BT, dev + 1);
	} else if (screen == S_OUT) {
		over_close();
	} else {
		unsaved = 1; /* something may have been chosen there */
		switch (screen) {
		case S_SONG: over_close(); break;
		case S_STYLE: go_setting(SET_STYLE); break;
		case S_SETTINGS: settings_back(); break;
		case S_BT: phones_back(); break;
		default: go_home();
		}
	}
}

/* Play held: as through Home's wide tile, but Back leads from there to where it was held. A program is closed for it, except for those that
 * may lie under Now playing: and if it was opened by one of these, a book by its shelf or by Files, that one lies there. */
static void go_now(void)
{
	if (!lies_below(app_next - 1u))
		app_next = 0;
	np_open = playing; /* nothing else is to be seen on the way */
	if (on_air)
		app_quit(); /* also the radio's lists: it opens again */
	else if (app && !beside())
		app_end(0);
	if (screen == S_SONG)
		back();
	else if (!show_now())
		app_song(1);
}

/* M or Down held for 1.5 s: larger steps */
static int fast(int k)
{
	static uint32_t last;
	static int key, n;
	uint32_t now = clock_ms();
	n = k == key && now - last < 160 ? n + 1 : 0;
	key = k;
	last = now;
	return n > 12;
}

static int by_letters(void) { return screen == S_MUSIC && grid == AS_LIST; } /* so many folders that Next and Prev go through them like that */

/* the first of a name, without its accent */
static uint32_t letter(int i)
{
	const char *s = ent_name(i);
	return g_letter(&s);
}

enum { ELSEWHERE, STEPPED, ANEW }; /* a button has led to another page; or to an entry of this one, and then to one that was not in the list before */

/* Among tiles, of which there may be two in a row */
static int step_in_tiles(int k)
{
	int n = list_count(), old = sel, two = 1 + in_twos(), rows = (n + two - 1) / two, way = STEPPED;
	if (k == KEY_NEXT && alone()) {
		play_key();
		return ELSEWHERE;
	}
	if (k == KEY_PREV && (!sel || alone()) && (menu_on() || !win_at)) {
		back();
		return ELSEWHERE;
	}
	sel += k == KEY_NEXT ? 1 : k == KEY_PREV ? -1 : k == KEY_DOWN ? two : -two;
	if (k == KEY_DOWN && sel >= n && old / two < rows - 1)
		sel = n - 1; /* the last row is half full */
	if (sel < 0 || sel >= n) {
		int row = screen == S_MUSIC ? folder_step(sel < 0 ? -1 : 1) : -1, last = (rows - 1) * two + old % two;
		if (row >= 0) {
			sel = row;
			top = 0;
			way = ANEW;
		} else {
			sel = k == KEY_NEXT ? 0 : k == KEY_DOWN ? old % two && n > 1 : last < n ? last : n - 1;
		}
	}
	if (gap(sel))
		sel += k == KEY_NEXT ? 1 : -1;
	return way;
}

/* In a list. Next and Prev only come here in one of so many folders that they lead to where another letter begins */
static int step_in_rows(int k, int quick)
{
	int n = list_count(), old = sel, d = k == KEY_MENU || k == KEY_PREV ? -1 : 1, way = STEPPED;
	if (!n)
		return ELSEWHERE;
	do
		sel += d;
	while (turn && sel > 0 && sel < n && letter(sel) == letter(sel - 1));
	if (quick && !turn && n > 2 * ROWS) {
		sel += 5 * d;
		if (d < 0 ? sel < 0 && old : sel >= n && old < n - 1)
			sel = d < 0 ? 0 : n - 1; /* stop at the end before going around */
		jump_on = 1;
		jump_t = clock_ms();
		if (by_letters())
			show_toast(SAID("\ue003 Next letter"));
		way = ANEW;
	}
	if (sel < 0 || sel >= n) {
		int row = screen == S_MUSIC ? folder_step(d) : -1;
		if (row >= 0) {
			top = 0;
			way = ANEW;
		}
		sel = row >= 0 ? row : d < 0 && !ASKS ? n - 1 : 0; /* to a yes leads only VOL: M and Play in turn delete nothing */
	}
	if (turn) /* what begins with this letter is in sight, too */
		top = sel < nent - ROWS ? sel : 0;
	return way;
}

/* In all other lists Next leads on to what the row stands for, and Prev back, except where the row has a value: then they change that */
static void step_aside(void)
{
	int row = screen == S_SETTINGS || screen == S_SONG ? setting(sel) : NROWS;
	if (turn < 0 && !has_value(row)) {
		back();
	} else if (bt_menu()) {
		dev = sel - 1;
		go(S_DEV, 0);
	} else if (row == SET_TONE) {
		row_open(SET_TONE, APP_TONE);
	} else if (!ASKS && (screen != S_BT || sel)) { /* only Play means yes; and right on the switch would turn it off */
		play_key();
	}
}

/* M, VOL, Next or Prev: to another entry, and only what that changes is drawn */
static void step(int k)
{
	int old = sel, top_was = top, quick = fast(k), way = STEPPED;
	if (screen == S_HOME) {
		home_key(k);
	} else if (tiled()) {
		way = step_in_tiles(k);
	} else if (turn && !by_letters()) {
		step_aside();
		way = ELSEWHERE;
	} else {
		way = step_in_rows(k, quick);
	}
	if (way == ELSEWHERE)
		return;
	follow();
	if (way == STEPPED && sel == old)
		return;
	ui_scroll = 0;
	slide(0);
	if (way == ANEW || top != top_was || screen == S_STYLE || (screen == S_MUSIC && !grid && nent <= SHORT_LIST)) { /* there is a cover to change, too */
		draw_screen();
		return;
	}
	slide_step();
	if (screen == S_HOME) {
		draw(0, HDR_H); /* the name */
		draw(NAME_Y, 17); /* and that of the headphones */
	} else if (explained()) {
		int y = ROW_Y0 + list_count() * ROW_H; /* there may be a picture (ui_below()) */
		y = y < SAY_Y ? y : SAY_Y;
		draw(y, LCD_H - y);
	}
}

/* one key press on any screen except the player's own and the recorder */
void ui_key(int k)
{
	turn = k == KEY_NEXT ? 1 : k == KEY_PREV ? -1 : 0;
	bt_list();
	if (k == KEY_NOW) {
		if (keys_hold)
			go_now();
		return;
	}
	if (app_shows() && (ringing || app_now == APP_CHARGE || (k != KEY_VOLUP && k != KEY_VOLDN && k != KEY_POWER))) {
		if (!app->key(k))
			app_end(0);
		else if (np_open) /* only now: drawing that takes the program out of memory */
			draw_screen();
		return;
	}
	bt_auto_sel = 0; /* the user is choosing now */
	switch (k) {
	case KEY_VOLUP: volume_step(1); break;
	case KEY_VOLDN: volume_step(-1); break;
	case KEY_PLAY: play_key(); break;
	case KEY_BACK: back(); break;
	case KEY_MENU:
	case KEY_DOWN:
	case KEY_NEXT:
	case KEY_PREV: step(k); break;
	}
}
