/* The loop: what the player does as long as it runs. While a song plays the same happens between two pieces of it (ticks()). */
#include "shell.h"
#include "audio.h"
#include "chime.h"
#include "lcd.h"
#include "lyrics.h"
#include "nand.h"
#include "recapp.h"
#include "recorder.h"
#include "steps.h"
#include "tapes.h"
#include "trial.h"
#include "usbdev.h"
#include "wires.h"

const char os_version[] = VERSION;
static uint32_t rec_t; /* the recorder has been there since then */

#ifdef SIM
static void sim_check(void)
{
	int n = list_count();
	sim_must(sel >= 0 && (sel < n || !sel), "selection outside the list");
	sim_must(top >= 0 && top <= sel && sel < top + in_sight(), "selection out of sight");
	sim_must(!tiled() || !(top & 1), "tiles out of step");
	sim_must(playing || (!np_open && !opening && !live && !np_paused && screen != S_SONG && (screen != S_OUT || on_air || APP_ALONE || open_app)),
		"player screen without a song");
	sim_must(on_air ? !playing : !air_paused && screen != S_RADIO && radio_state == RADIO_OFF, "the radio, and where it stands");
	sim_must(!on_air || sim_radio(), "somebody has taken the place of the radio, which may go on or has to be ended");
	sim_must(screen != S_DEV || dev < bt_ndev, "device menu without a device");
	sim_must((screen != S_APP && screen != S_RADIO && screen != S_REC) || app || np_open, "a program that is not there");
	sim_must(!app_under || np_open || screen == S_SONG || screen == S_OUT || screen == S_ASK, "a program under nothing");
	sim_must(screen != S_ASK || ask != ASK_APP || (app && !np_open), "a question whose program is gone");
	sim_must(!np_open || (screen != S_SONG && screen != S_OUT && screen != S_ASK), "Now playing over its own menu, which leads back to it");
	sim_must(!app || app_shows() || screen == S_REC || screen == S_SONG || screen == S_OUT || screen == S_ASK, "a program without its screen");
	sim_must(!app || !app->alone || (!playing && !on_air), "a program that needs the sound for itself");
	sim_must(!ringing || open_app || (app && app_now == APP_RING) || chime_n >= 0 || app_busy > 1, "something is to ring, and nobody hears it");
	sim_must(win_at >= 0 && win_at <= win_all, "place in the folder");
	sim_must(screen != S_SETTINGS || n <= in_sight(), "settings out of sight");
	extern uint32_t sim_pieces;
	static uint32_t came, came_t; /* so many pieces of sound were over, and when that was another number last. Not how far the song is: a short one is read at once */
	static uint32_t asked_t; /* the menu of the power button rests the sound, and has a loop of its own */
	if (!playing || np_paused || sim_pieces != came || clock_ms() - asked_t > 1000) {
		came = sim_pieces;
		came_t = clock_ms();
	}
	asked_t = clock_ms();
	sim_must(clock_ms() - came_t < 8000, "a song stands still, and nobody has paused it");
	for (int s = 0; s < NSETTINGS; s++)
		sim_must(group_of[s], "a setting without a tile");
}
#endif

/* The startup sound goes on while Home is already there, but not when there is something else to hear. */
void chime_tick(void)
{
	if (chime_n >= 0 && !chime(req || open_app || open_air)) {
		apply_volume();
		if (req)
			guard_user_play(); /* the end of the sound has closed the speaker again */
	}
}

static void recapp_background(void)
{
	tele_update();
	if (usb_wish >= USB_DRIVES)
		taken_over();
	bt_poll();
	if (battery_look())
		draw_status();
	uint32_t now = clock_ms();
	message_tick(now);
	idle_tick(now);
	light_tick(now);
	clock_tick();
}

/* What the buttons are for when they are held (keys.h), on the page that is on show */
static void keys_mean(void)
{
	keys_seek = moving() || (screen == S_APP && app->seek); /* Next and Prev wind there, or turn the dial */
	/* Play leads to what sounds, or sounded last. Not from there, nor out of a question, or of work that is going on; and a film is what
	 * sounds itself. */
	keys_hold = (playing || on_air || (play_name[0] && HAS(store_of(play_dir)))) && !moving() && !ringing && screen != S_ASK && screen != S_OUT
		&& !(app && (app->alone || (uint32_t)app_now - APP_FILEASK < APP_SHELF - APP_FILEASK));
}

/* The number of the song, and its lyrics. 1 = they are still being looked for */
static int song_tick(uint32_t now)
{
	static uint32_t t;
	if (!live || !looking || app_busy) /* never two at once that go through folders */
		return 0;
	if (now - t < 20)
		return 1;
	int was = song_row(), had = lyrics;
	if (look_around(20) && np_open)
		draw(0, lyrics ? LCD_H : HDR_H); /* that number, and the line that is sung now */
	if (lyrics != had && same_row(was))
		draw_screen();
	t = clock_ms();
	return 1;
}

/* What moves on the display, and what has become ready: the light on its way, a long name, the next piece of a cover */
static void picture_tick(uint32_t now)
{
	static uint32_t t;
	uint32_t gone = now - t;
	if (gone >= (left ? 10 : 32)) {
		t = now;
		if (left)
			slide_step();
		else
			turn_tick(gone);
	} else if (unsaved && !left) {
		unsaved = 0;
		settings_save();
	}
	if (now - scroll_t > scroll_ms) {
		scroll_t = clock_ms();
		scroll_tick();
		scroll_ms = clock_ms() - scroll_t;
		scroll_ms = scroll_ms < 20 ? 45 : 3 * scroll_ms; /* the covers begin anew after each drawing: slow ones leave them time to get on */
	}
	if (app_shows() && !np_open)
		app->tick();
#ifdef SIM
	int wall_was = have_wall;
	if (!left && !g_over && !(app_shows() && app_full))
		sim_settled(draw_screen, np_open ? 1 : own_page() ? 2 : screen == S_HOME && sounding() ? 3 : waits() ? 4 : 0);
	if (wall_was != have_wall) /* the check was the first to miss the card */
		draw_screen();
#endif
	if (left)
		return;
	if (!app && screen == S_HOME && clock_ms() - pressed_t > 500) /* it stops for a button, and would begin anew before that is acted upon */
		covers_ready();
	int i = cover_step(cover_top());
	if (i >= COVER_SONG || (i >= 0 && alone())) /* what is known of it, too, and the light around it */
		draw(0, LCD_H);
	else if (i >= 0)
		draw_lit(entry(i));
}

/* All that goes on by itself, one after the other. What it changes on the display is drawn at once. */
void ticks(void)
{
	if (lamp)
		light_up();
	tele_update();
	if (usb_wish >= USB_DRIVES)
		taken_over();
	clock_tick(); /* first: nothing else is about to begin */
	cable_tick();
	bt_tick();
	bt_list();
#ifdef SIM
	sim_check();
	sim_turn();
#endif
	plugs_tick();
	if (waited)
		draw(waited = 0, 3);
	uint32_t now = clock_ms(); /* not earlier: a message shown by bt_tick() would lie in the future */
	keys_mean();
	if (soak && !ringing)
		soak_tick(now);
	sleep_tick();
	idle_tick(now);
	battery_tick(now);
	if (!ringing)
		store_tick(now);
	now = clock_ms();
	message_tick(now);
	jump_tick(now);
	ways_tick();
	if (busy_bt())
		wake_t = now;
	in_place();
	int looks = song_tick(now);
	if (app && (app_busy || (FINDS && !looks)) && (dark || np_open)) /* the Library goes on reading, and writing down what is to be played */
		app->tick();
	if (app_busy == APP_OVER)
		app_end(0);
	now = clock_ms(); /* both may have lit the display */
	if (app_busy)
		used_t = now;
	if (dark)
		return;
	if (!app_busy) /* a program at work sees for itself whether the card is in; one that is being formatted cannot be read */
		card_tick(now);
	if ((!app || app_now != APP_CHARGE) && light_tick(now)) /* that page sees to its light itself */
		return;
	tape_told();
	picture_tick(now);
}

/* A program that has been asked for while something else had to end first. The recorder has a loop of its own (rec_turn()) */
static void open_wanted(void)
{
	int which = open_app - 1;
	open_app = 0;
	if (app || app_under) /* else the row that has opened it is still to be returned to */
		app_quit();
	if (which != APP_MIC) {
		app_begin(which);
		light_up();
	} else if (!app_load(app_now = which)) {
		app_end("Can't open: try again");
	} else {
		screen = S_REC;
		page_comes();
		rec_t = clock_ms();
		recapp_open();
	}
}

/* One turn of the loop while the recorder is there. It moves on its own, keys or not. This lies in the recorder's part (link.ld): so it is main() that closes it.
 * 1 = now */
static __attribute__((noinline)) int rec_turn(int k)
{
	recapp_background();
	bt_key(); /* a headset key means nothing here, and must not start the music later */
	if (open_app) /* an alarm: what was recorded is saved, and the recorder closed */
		k = KEY_BACK;
	else if (keys_past || wake(k))
		k = KEY_NONE;
	if (k == KEY_VOLUP || k == KEY_VOLDN)
		return 0;
	if (k == KEY_POWER) {
		do_power();
	} else if (k != KEY_NONE && !recapp_key(k)) {
		sleep_t += clock_ms() - rec_t; /* the sleep timer stood still, as the title line showed */
		return 1;
	} else {
		recapp_pump();
		if (k == KEY_NONE)
			delay(1);
	}
	return 0;
}

void *main(void)
{
	start();
	for (;;) {
		wdt_feed();
		chime_tick();
		if (open_app && screen != S_REC)
			open_wanted();
		if (req) {
			run_player();
			continue;
		}
		if (open_air) {
			open_air = 0;
			air_open();
		}
		int k = keys_poll();
		if (screen == S_REC) {
			if (rec_turn(k))
				app_end(0);
			continue;
		}
		if (k != KEY_NONE && remote) { /* for the radio, or for music that has ended meanwhile */
			if (on_air)
				air_key(k);
			else if (screen == S_APP && app->alone && !app->key(k))
				app_end(0);
			remote = k = KEY_NONE;
		}
		if (on_air)
			air_tick();
		ticks();
		int too_late = open_app || (keys_past && (k <= KEY_PLAY || k == KEY_FWD || k == KEY_RWD)); /* the page for which it was pressed has gone by itself */
		if (k == KEY_NONE || too_late)
			delay(1);
		else if (wake(k))
			continue;
		else if (k == KEY_POWER)
			do_power();
		else
			ui_key(k);
	}
}
