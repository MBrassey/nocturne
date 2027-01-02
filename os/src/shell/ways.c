/* Where somebody is: the screen, the chosen entry and the first one in sight. And the ways from one to another. */
#include "shell.h"

SHARED int screen, sel, top;
SHARED struct position under;

/* The one that somebody has before them. Now playing is the same over whatever it lies, and the two of Find music are one to the listener */
static int page(void) { return np_open ? -1 : screen == S_APP && !FINDS ? S_APP + app_now : screen; }

/* Every page comes by here, whatever has brought it: a button, or a card that is out, an alarm, headphones, the end of a film. From one folder to another:
 * show_dir() */
void page_comes(void)
{
	static int was;
	if (was == page())
		return;
	was = page();
	keys_anew();
}

#ifdef SIM
/* ..and which folder: sim.c watches that a button is told to the page on which it went down */
uint32_t sim_page(void)
{
	uint32_t h = (uint32_t)page();
	for (const char *s = screen == S_MUSIC && !np_open ? cwd : ""; *s; s++)
		h = h * 31 + (uint8_t)*s;
	return h;
}
#endif

/* scrolls just far enough to have the selected entry in sight. Where a list was, there may be tiles now, in twos */
void follow(void)
{
	int step = 1 + tiled(), row = sel / step * step;
	top = top / step * step;
	if (sel < top)
		top = row;
	else if (sel >= top + in_sight())
		top = row + step - in_sight();
}

void go(int s, int row)
{
	screen = s;
	sel = row;
	top = ui_scroll = 0;
	if (s != S_HOME)
		follow();
	slide(0);
	draw_screen();
}

/* A song that had to end for a program is there to go on with, or the radio. That is asked here, where Play is the answer. */
void go_home(void)
{
	int again = playing || on_air ? 0 : cut_song;
	if (wanted(SONG_NOT))
		return;
	if (again)
		home_sel = again > 1 ? H_RADIO : H_NOW;
	wake_t = clock_ms(); /* time for the answer */
	go(S_HOME, home_sel);
	if (again) {
		cut_song = 0;
		show_toast(again > 1 ? SAID("Continue the radio?") : SAID("Continue your song?"));
	}
}

/* the list that has this setting, highlighted there */
MORE void go_setting(int what)
{
	int row = 0;
	screen = S_SETTINGS;
	group = group_of[what];
	while (setting(row) != what)
		row++;
	go(S_SETTINGS, row);
}

/* Over Now playing: the song's options, or (S_OUT), when Play is pressed while the headphones are away, whether to
 * wait for them or use the speaker on purpose. */
void over_open(int s)
{
	under = (struct position){ screen, sel, top };
	screen = s;
	sel = top = np_open = ui_scroll = 0;
	keys_hold = 0; /* Play held leads out of no question. Of the menu it does: ui_tick() says so at the next turn */
	if (s == S_SONG && part)
		sel = SET_TONE + 3; /* SONG_PART */
	follow();
	draw_screen();
}

void over_close(void)
{
	screen = under.screen;
	sel = screen == S_MUSIC && !nent ? folder_again() : under.sel; /* card_start() needed its place */
	top = under.top;
	if (screen != S_HOME && sel >= list_count()) /* the list may have become shorter */
		sel = top = 0;
	if (screen != S_HOME)
		follow();
	np_open = playing;
	ui_scroll = 0;
	draw_screen();
}

/* to the screen of what sounds; 0 = nothing does */
int show_now(void)
{
	if (playing)
		song_view();
	else if (on_air)
		air_open();
	return playing || on_air;
}
