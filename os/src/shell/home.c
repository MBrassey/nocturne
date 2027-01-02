/* Home: two large tiles, a wide one with what is heard right now, and four small ones. */
#include "shell.h"
#include "viz.h"

SHARED const struct home tiles[NHOME] = {
	{ &i_notes, "Music", { 4, 19, 58, 58 } }, { &i_bt, "Bluetooth", { 66, 19, 58, 58 } }, { &i_now, "Now playing", { 4, 96, 120, 29 } },
	{ &i_more, "More", { 4, 129, 28, 28 } }, { &i_radio, "Radio", { 35, 129, 28, 28 } },
	{ &i_gear, "Settings", { 65, 129, 28, 28 } }, { &i_power, "Power", { 96, 129, 28, 28 } },
};
SHARED int home_sel, now_bar = -1;
#define BAR_Y (tiles[H_NOW].at.y + 21)

static const char *music_word(void) { return stores ? "Music" : card_bad ? "Bad card" : "No card"; }

/* Home's wide tile: the station, or the song */
const char *now_title(char *khz)
{
	if (on_air)
		return radio_name[0] ? radio_name : radio_khz && radio_state != RADIO_SEARCHING ? khz_str(khz, radio_khz) : air_paused ? "Radio" : "Searching";
	return playing || play_name[0] ? np_title() : "Choose a song";
}

int bar_now(void)
{
	const struct region *r = &regions[set.region];
	return !on_air ? playing ? np_fill * BAR_W / (LCD_W - 16) : -1 : radio_khz ? (int)(radio_khz / FM_STEP - r->low) * BAR_W / (r->high - r->low) : -1;
}

int now_y(void) { return tiles[H_NOW].at.y + (now_bar < 0 ? 6 : 1); } /* where its words begin */

static void home_tile(int i, struct box b, int s)
{
	char khz[16];
	uint16_t c = s ? ui_ink : T->accent;
	if (i == H_NOW) {
		if (sounding()) /* small bars that follow the sound */
			for (int k = 0; k < 4; k++) {
				int h = 4 + (np_bar[k * 5 + 1] + np_bar[k * 5 + 3]) * 9 / 255;
				g_rrect(b.x + 6 + k * 5, b.y + 14 - h / 2, 3, h, 1, c);
			}
		else
			sign_at(&i_now, b.x + 2, b.y + 1, s);
		ui_text(&f_body, NOW_X, now_y(), BAR_W, now_title(khz), s ? c : T->text, s);
		if (now_bar >= 0) {
			g_rect(NOW_X, BAR_Y, BAR_W, 2, !s ? g_mix(T->surface, c, 4) : GLASS > 99 ? g_mix(T->sel, 0xffff, 9) : T->bg);
			g_rect(NOW_X, BAR_Y, now_bar, 2, c);
		}
		return;
	}
	const struct icon *sign = tiles[i].i;
	int note = i == H_MUSIC; /* the middle by eye is not that of the picture */
	sign_at(sign, b.x + (b.w - sign->w) / 2 - note, b.y + (b.h - sign->h) / 2 + note, s);
	if (i <= H_BT && !s) { /* the name of the headphones may be too long: then it is there while it can move */
		const char *name = i == H_MUSIC ? music_word() : bt_word();
		int w = g_width(&f_body, name);
		FIT(&f_body, name, NAME_W);
		if (w > NAME_W && i != sel)
			w = g_width(&f_body, name = "Connected");
		w = w > NAME_W ? NAME_W : w;
		ui_text(&f_body, i && w > b.w ? END_X - w : b.x + (b.w - w) / 2, NAME_Y, NAME_W, name, T->text, i == sel); /* up to where the tiles end */
	}
}

void scene_home(void)
{
	char time[TR_ROOM];
	int now = clock_now();
	if (now >= 0)
		(ui_note[0] ? clock_str : clock_full)(time, now); /* beside the sleep timer, the bell and the sign of Bluetooth there is no room for "pm" */
	ui_status(sel >= H_MORE ? tiles[sel].name : now < 0 ? os_name : time, sel >= H_MORE ? T->accent : T->dim); /* the small ones have no room for a name */
	entries(home_tile, T->sel);
}

void home_key(int k)
{
	static int col; /* remembers which of the two big tiles we came from */
	if (sel <= H_BT)
		col = sel;
	switch (k) {
	case KEY_NEXT: sel = (sel + 1) % NHOME; break;
	case KEY_PREV: sel = (sel + NHOME - 1) % NHOME; break;
	case KEY_DOWN: told |= 1; sel = sel <= H_BT ? H_NOW : sel == H_NOW ? H_MORE + col * 2 : col; break;
	case KEY_MENU: sel = sel <= H_BT ? H_MORE + col * 2 : sel == H_NOW ? col : H_NOW; break;
	}
}

void home_play(void)
{
	home_sel = sel;
	if (strchr(toast, '?')) /* go_home() has asked: this is the answer */
		ui_hush();
	switch (sel) {
	case H_MUSIC: open_files(MUSIC); break;
	case H_BT: open_bt(); break;
	case H_NOW:
		if (show_now())
			break;
		if (play_name[0] && there(store_of(play_dir))) {
			song_again();
			break;
		}
		open_files(MUSIC);
		if (play_name[0])
			show_toast(SAID("Put the card back in"));
		break;
	case H_MORE: go(S_MORE, more_sel); break;
	case H_RADIO:
		if (on_air) {
			air_open();
			break;
		}
		end_song();
		open_air = 1;
		break;
	case H_SETTINGS:
		group = 0;
		go(S_SETTINGS, 0);
		break;
	default: key_inject = KEY_POWER;
	}
}

/* The line in "Now playing" goes on: only that is drawn, or all of the tile when the line comes or goes */
void bar_step(void)
{
	int was = now_bar;
	if (screen != S_HOME || (now_bar = bar_now()) == was)
		return;
	if (was < 0 || now_bar < 0)
		draw(tiles[H_NOW].at.y, tiles[H_NOW].at.h);
	else
		draw_box(NOW_X, BAR_Y, BAR_W, 2);
}
