/* The picture: one scene for everything that can be on show, drawn strip by strip through gfx.c. Here is also what moves in it by itself. */
#include "shell.h"
#include "recapp.h"
#include "viz.h"

SHARED uint32_t scroll_t, scroll_ms;

int moving(void) { return np_open || screen == S_RADIO; } /* a screen with a picture of what is heard */

void scene(void)
{
	int plain = np_open ? set.viz : app_shows(), behind = plain ? PLAIN : moving() || screen == S_STYLE ? WALL : CALM;
	style_backdrop(!np_open && (screen == S_HOME || menu_on()), behind); /* Style shows the built-in one: the card's looks the same in all colours */
	ui_says = away_word();
	if (np_open)
		scene_playing();
	else if (screen == S_HOME)
		scene_home();
	else if (grid_on())
		scene_grid();
	else if (menu_on())
		scene_tiles();
	else if (screen == S_ASK)
		scene_ask();
	else if (app_shows())
		app->scene();
	else
		scene_list();
	if (new_waits && screen == S_SETTINGS && !np_open && figures())
		point_there();
	if (away_shown() > 1 && !ui_told())
		dots(85, 9, T->accent, own_page() ? T->accent : g_mix(T->bg, T->accent, 6)); /* they stand still there: bt_tick() */
	ui_says = 0; /* not in what is drawn elsewhere: the recorder, the power menu */
	overlay();
}

void draw_box(int x, int y, int w, int h)
{
	int was = have_wall;
	if (dark || screen == S_REC)
		return;
	if (app_shows() && app_full) {
		app->scene();
		return;
	}
	gfx_box(scene, x, y, w, h);
	if (was != have_wall) /* it could not be read any more: the built-in one everywhere */
		gfx_box(scene, 0, 0, LCD_W, LCD_H);
}

void draw(int y, int h)
{
	if (h == LCD_H) { /* there may be no such row any more */
		ui_runs = ui_ways = 0;
		now_bar = bar_now();
	}
	bt_list();
	draw_box(0, y, LCD_W, h);
}

/* Whose covers are to be seen: the tiles from this entry on; or a song, which is the one that plays, or the one chosen in a list so short that
 * there is room below it. -1 = there is nothing to look for, or a program has their memory */
MORE int cover_top(void)
{
	static const struct box room[] = { { 16, 55, 96, 96 }, { 40, 90, 48, 48 }, { 40, 102, 48, 48 } }; /* below so many songs */
	if (app)
		return -1;
	if (np_open)
		return -1 - set.viz; /* or THE_VIZ */
	if (grid_on())
		return top;
	cover_of[0] = play_dir;
	cover_of[1] = play_name;
	cover_at = (struct box){ 3, 1, COVER / 2, COVER / 2 };
	if (screen == S_SONG)
		return COVER_SONG;
	if (screen != S_MUSIC)
		return -1;
	int n = nent - 1;
	if (nent > SHORT_LIST || sel >= nent || loose == LISTED || ent_kind(sel) != K_SONG)
		return -1;
	cover_of[0] = ent_dir(sel);
	cover_of[1] = ent_name(sel);
	cover_at = room[n];
	return n ? COVER_SONG : COVER_LARGE;
}

void draw_screen(void)
{
	bt_list();
	page_comes();
	if (!in_place())
		return;
	if (screen != S_APP) /* Style shows the colours of its row, all else those that were chosen (Books has some of its own) */
		ui_show(screen == S_STYLE ? sel : theme_idx);
	under_way();
	viz_begin();
	int from = cover_top();
	if (from == THE_VIZ)
		cover_step(from);
	else
		covers_look(from);
	draw(0, LCD_H);
}

void redraw(void)
{
	if (screen == S_REC)
		recapp_redraw();
	else
		draw_screen();
}

/* The battery, the bell and the sleep timer: in the title line, and in the lists that have them too. */
void draw_status(void)
{
	if (screen == S_REC)
		recapp_title();
	else if (!np_open && (screen == S_SONG || screen == S_SETTINGS))
		draw_screen();
	else
		draw(0, HDR_H);
}

/* A name that does not fit runs: only the place where it does so is drawn */
static void draw_running(void)
{
	char khz[16];
	if (screen == S_HOME) {
		if (sel == H_NOW && g_width(&f_body, now_title(khz)) > BAR_W)
			draw_box(NOW_X, now_y() - 1, BAR_W, 17);
		else if (sel == H_BT && g_width(&f_body, bt_word()) > NAME_W)
			draw_box(END_X - NAME_W, NAME_Y - 1, NAME_W, 17);
	} else if (grid_on()) {
		struct box b = entry(sel);
		int one = alone();
		if (ui_runs)
			draw_box(one ? 3 : b.x + (b.w > 60) * BESIDE, ui_runs - 1, one ? 122 : 62, 18);
	} else if (screen == S_APP) {
		if (ui_runs)
			draw_box(8, ui_runs, 113, 21);
	} else if (screen == S_ASK || screen == S_OUT) {
		if (title_runs)
			draw_box(0, (screen == S_ASK ? quest_y : OUT_Y) - 2, LCD_W, 20);
	} else if (screen == S_SONG) {
		if (title_runs)
			draw_box(SONG_X, 18, SONG_W, 31);
	} else if (!menu_on() && sel < list_count()) {
		char buf[NAME];
		struct item it;
		list_item(sel, &it, buf);
		if (g_width(&f_body, it.label) > label_w(&it))
			draw_box(8, ROW_Y0 + (sel - top) * ROW_H, 113, 21);
	}
}

/* What turns by itself: the star round the headphones, the body of a row of System. So many ms are gone since the picture before */
void turn_tick(uint32_t gone)
{
	if (np_open)
		return;
	if (waits())
		draw(STAR_Y - 20, 40);
	if (screen == S_SETTINGS && group >= G_SYSTEM && !sounding()) { /* else its code would have to be read each time */
		int y = ROW_Y0 + group_size() * ROW_H;
		spun += (uint16_t)(gone * 9);
		draw(y, LCD_H - 5 - y); /* without words below it, it reaches down to there */
	}
}

/* Some 20 times a second: a name that runs, the dots that wait, the bars beside what sounds */
void scroll_tick(void)
{
	static int last;
	if (np_open) {
		np_step();
		return;
	}
	memset(np_run, 0, sizeof(np_run));
	ui_scroll++;
	if (ui_scroll > UI_REST && covers_wait && cover_top() >= 0 && clock_ms() - wake_t < 4000)
		ui_scroll = UI_REST; /* the pictures come first: they are made where names are drawn */
	int moved = ui_scroll > UI_REST || last > UI_REST;
	last = ui_scroll;
	if (screen == S_HOME && sounding() && (ui_scroll & 1))
		draw_box(tiles[H_NOW].at.x + 6, tiles[H_NOW].at.y + 3, 18, 22);
	if (moved)
		draw_running();
}
