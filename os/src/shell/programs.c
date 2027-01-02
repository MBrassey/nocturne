/* Programs (app.h): what opens them, what is on show while one is there, and where it leads back to. */
#include "shell.h"
#include "chime.h"
#include "files.h"
#include "lists.h"
#include "recapp.h"
#include "recorder.h"
#include "tapes.h"
#include "usbdev.h"

SHARED int app_now, open_app, more_sel;
int app_full;
struct app_row app_row;
uint16_t app_next;
uint8_t app_page, ringing;
_Static_assert((int)APP_PHOTOS == PHOTOS && (int)APP_BOOKS == BOOKS, "programs out of step with the kinds of files");
_Static_assert((int)PROGRAMS <= THEN_APP, "no room for the number of a program");
_Static_assert(RING_SOON >> 4 == RING_ALARM && RING_ALARM == 1, "clock_tick()");

int app_shows(void) { return app && (screen == S_APP || screen == S_RADIO); }
/* Its picture is not made by scene() alone, and begins again when it is asked for */
int own_page(void) { return app && screen == S_APP && !np_open && app->own; }

/* Now playing opens over these programs, and Back leads to them again */
int lies_below(uint32_t which)
{
	return which < PROGRAMS && (1u << APP_RECORDER | 1u << APP_LIBRARY | 1u << APP_LARGE | 1u << APP_FILES | 1u << APP_LIQUID | 1u << APP_SHELF | 1u << APP_BOOKSHELF) >> which & 1;
}
int beside(void) { return lies_below((uint32_t)app_now); }

/* The Library has something to do there. What nobody waits for is done in the dark, or while nothing moves; and in the menu of the song the
 * cover needs the room. So does the second look of Now playing: in a pause it stays, and while the song plays it begins anew after that. */
static int to_work(void) { return app_works && FINDS && (dark || (np_open && (np_paused ? !set.viz : app_works > 1))); }

/* A program is in memory as long as it is on show, or has something to do. Under Now playing its code makes room for the wallpaper and the
 * cover. 0 = it was to be seen, but could not be read, and is closed. */
MORE int in_place(void)
{
	int seen = screen == S_APP && !np_open;
	if (app_under && (seen || to_work())) {
		app_again(app_now, seen);
	} else if (!seen && app && (app_under || (np_open && beside()))) {
		jump_on = 0; /* its text is the program's */
		app_aside();
	}
	if (!seen || app)
		return 1;
	app_end("Can't open: try again");
	return 0;
}

/* returns the screen with the row that opened it, if there was one */
int app_quit(void)
{
	int to = app_row.back, open = app || app_under;
	app_row.back = 0;
	jump_on = 0; /* its text is the program's */
	if (app_under) /* it may have something to put in order */
		app_again(app_now, 1);
	if (app && app->close)
		app->close();
	if (open) {
		app_unload();
		app_full = 0;
		under.screen = S_MORE; /* over a song that was chosen in it something may still be open: that has the tiles below it now */
		under.sel = more_sel;
	}
	return to;
}

/* A program goes back to its row on screen `to`, or, if that is of a song which is over by now, to what lay below. */
static MORE void row_end(int to)
{
	if (to == S_MUSIC) {
		if (app_row.row) { /* the bar below its folders */
			screen = to;
			show_dir(folder_find());
		} else { /* there was nothing in it */
			open_files(browse);
		}
		return;
	}
	under = app_row.below;
	if (to == S_SONG && under.screen == S_MUSIC)
		under.sel = folder_again();
	if (to == S_SONG && !playing) {
		screen = to;
		over_close();
	} else if (to == S_SONG) {
		go(to, app_row.row);
	} else {
		go_setting(app_row.row);
	}
}

/* To where the program was opened that has just ended. to: the screen with its row, or 0; plays: that was the radio, and it still sounds */
static void way_back(int to, int plays)
{
	if (app_now == APP_CHARGE) { /* what was there before, with the same row highlighted */
		go(to, to == S_MUSIC ? folder_anew(app_row.row) : app_row.row);
	} else if (app_now == APP_RADIO) {
		home_sel = plays ? H_NOW : H_RADIO;
		if (!plays) {
			air_close();
			forget_away();
		}
		go_home();
	} else if (to) {
		row_end(to);
	} else if (OF_FILES(app_now)) {
		screen = S_MUSIC;
		int row = folder_again();
		if (browse == PHOTOS && nent == 1) /* it was entered without being chosen */
			back();
		else
			show_dir(row);
	} else if (app_now == APP_USB) {
		open_files(browse);
	} else {
		go(S_MORE, more_sel);
	}
}

/* on to the next, or back to where it was opened, or to what an alarm has interrupted */
void app_end(const void *why)
{
	int next = app_next, then = ringing, plays = app_now == APP_RADIO && sounding() && radio_state != RADIO_FAILED;
	if (APP_ALONE)
		forget_away();
	int to = app_quit(), served = app_now == APP_USB && USB_SERVED;
	if (served)
		usb_wish = USB_CONTENT;
	if (app_now == APP_USB || (card_news && !next && !open_app)) { /* what has the computer brought, or a card meanwhile? */
		card_news = 0;
		look_for_update(app_now == APP_USB ? PAGE_LONG_LOOK : PAGE_LOOK);
		app_unload();
	}
	if (open_app) {
		screen = S_HOME; /* not to be seen */
		return;
	}
	if (app_now == APP_CHARGE) /* nobody has asked for that page */
		why = 0;
	if (next == NEXT_MUSIC) {
		app_next = (uint16_t)(next >> 8);
		open_files(MUSIC);
	} else if (next) {
		app_next = (uint16_t)(next >> 8);
		app_row.back = to;
		app_begin((next & 0xff) - 1);
	} else if (then || served || (app_now == APP_UPDATE && !to)) {
		go_home();
	} else {
		way_back(to, plays);
	}
	if (why)
		show_toast(why);
}

/* What rings (ringapp.c) cannot be read. This here is always there, and needs no file and no setting: one beep after the other, on the loudspeaker, for more
 * than six minutes or until any button is pressed (wake()). */
static MORE unsigned signal(unsigned n)
{
	if (n >> 13)
		key_inject = KEY_BACK; /* nobody comes */
	return n & 3 ? 0 : 74;
}

static void ring_alone(void)
{
	guard_loud = 1;
	chime_own = signal;
	chime_start(SND_OWN);
	if (alarm_look() & RING_TIMER)
		ticking.state &= (uint8_t)~TIMER_RUNS;
	if (app_load(APP_ALARMS)) /* the next one has to be worked out all the same */
		app->close();
	else
		alarm_arm(); /* or this one would be tried for ever */
	app_unload();
	app_awake();
}

void app_begin(int which)
{
	app_now = which;
	if (which < APPS)
		more_sel = which + (which > 0); /* also after an alarm: its settings are there */
	screen = which == APP_RADIO ? S_RADIO : S_APP;
	page_comes(); /* before it is read: what somebody presses meanwhile is for this one */
	ui_show(theme_idx);
	sel = top = ui_scroll = 0;
	if (!app_load(which)) {
		app_end("Can't open: try again");
		if (ringing)
			ring_alone();
	} else {
		int shows = app->open();
		if (shows > 0)
			draw_screen();
		else
			app_end(shows ? 0 : SAID("Can't show this file"));
	}
}

/* From a row in Settings, the equalizer also in the options of the song. */
MORE void row_from(int row)
{
	app_quit(); /* the Library or Files may be there, and only one has room */
	app_next = 0;
	app_row = (struct app_row){ screen, row, under };
}

void row_open(int row, int which)
{
	row_from(row);
	app_begin(which);
}

int app_alone(int which)
{
	if (ask_tape())
		return 0;
	int air = on_air && !air_paused;
	air_close();
	end_song();
	if (air)
		cut_song = 2;
	open_app = which + 1;
	return 1;
}

/* A new minute and the bell in the title, and what is to ring: a program for that opens (ringapp.c), once everything else is closed. That it is asked
 * for is not enough: what begins by itself in the same turn of the loop may take its place, as a film that follows another one. So until its page is
 * there it is asked for again */
uint8_t was_heard;
MORE void clock_tick(void)
{
	int r = alarm_look(), sounds = sounding();
	if (dark && !sounds && screen != S_REC)
		r |= r >> 4; /* RING_SOON: then it gets light before that */
	if (alarm_bell() || ((r & NEW_MINUTE) && screen == S_HOME))
		draw_status();
	if (!(r & RINGS) || (ringing && app && app_now == APP_RING) || open_app || open_air || app_busy > 1) /* what is about to begin comes first, or it
		* would get in between */
		return;
	ringing = (uint8_t)(RINGING | (app || app_under ? app_now + 1 : 0) | sounds * THEN_SOUND);
	was_heard = (uint8_t)guard_heard();
	end_song();
	app_song(0);
	open_app = APP_RING + 1;
}

void app_draw(int y, int h)
{
	if (!np_open) /* else the song's screen lies over it */
		draw(y, h);
}

void app_counted(void)
{
	if (np_open)
		draw(0, HDR_H);
}

__attribute__((no_icf)) void app_counted_large(void) /* the same: each lies with the program that needs it (link.ld) */
{
	if (np_open)
		draw(0, HDR_H);
}

int app_play(int on)
{
	if (on && bt_away && guard_jack() != JACK_PHONES) {
		over_open(S_OUT);
		return 0;
	}
	if (on)
		guard_user_play();
	else
		guard_quiet();
	bt_resume = !on && guard_lost();
	ask_where(screen == S_APP);
	return on;
}

int recording(void) { return app && app_now == APP_MIC && rec_active(); }

/* ---------- More: a tile for each program, with a gap behind the first one ---------- */

void more_row(int i, struct item *it)
{
	static const struct tile row[APPS] = {
		[APP_LIBRARY] = { &i_find, "Find music" }, [APP_PHOTOS] = { &i_photo, "Photos" }, [APP_VIDEOS] = { &i_video, "Videos" },
		[APP_BOOKS] = { &i_book, "Books" }, [APP_RECORDER] = { &i_mic, "Recorder" }, [APP_CLOCK] = { &i_clock, "Clock" },
		[APP_ALARMS] = { &i_bell, "Alarms" }, [APP_TONE] = { &i_tone, "Equalizer" }, [APP_FILES] = { &i_folder, "Files" },
		[APP_STEPS] = { &i_steps, "Steps" }, [APP_PULSE] = { &i_pulse, "Pulse" }, [APP_LIQUID] = { &i_liquid, "Liquid" } };
	i -= i > 0;
	it->icon = row[i].icon;
	it->label = row[i].name;
}

void more_play(void)
{
	more_sel = sel;
	sel -= sel > 0;
	if (OF_FILES(sel))
		open_files(sel);
	else if (sel == APP_PULSE)
		app_alone(sel);
	else
		app_begin(sel);
}
