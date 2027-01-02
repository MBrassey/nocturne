/* What goes on when nobody presses a button: the light goes out, the battery is looked after, the player switches itself off. */
#include "shell.h"
#include "audio.h"
#include "chime.h"
#include "nand.h"
#include "powermenu.h"
#include "recapp.h"
#include "steps.h"
#include "tapes.h"

int dark;
uint32_t hand_t; /* a button was last pressed */
SHARED uint32_t wake_t, used_t, sleep_t;
SHARED int dim_to = -1, lamp, soak, sleep_i;

static uint32_t sleep_left(void) /* ms */
{
	uint32_t all = (sleep_i == 3 ? 60u : (uint32_t)sleep_i * 15u) * 60000u, gone = clock_ms() - sleep_t;
	return gone < all ? all - gone : 0;
}

const char *sleep_word(char *b)
{
	if (!sleep_i)
		return "Off";
	tr_num(b, "_ min", (sleep_left() + 59999) / 60000);
	return b;
}

void sleep_step(void)
{
	sleep_i = next_value(sleep_i, 4);
	sleep_t = clock_ms();
	draw_screen();
}

void light_up(void)
{
	wake_t = clock_ms();
	int was = dark;
	dark = lamp = 0;
	if (was) {
		lcd_sleep(0); /* the picture is drawn in the time that the panel needs */
		redraw();
	}
	if (was || dim_to >= 0)
		backlight_on(set.backlight);
	dim_to = -1;
}

void recapp_light(void) { light_up(); }

void app_awake(void)
{
	used_t = clock_ms();
	light_up(); /* a key of the headphones may have come while it was dark */
}

/* So does the light, much earlier. 1 = it is out, or on its way. */
int light_tick(uint32_t now)
{
	static uint32_t t;
	if (dark)
		return 1;
	if (dim_to < 0) {
		int32_t ms = off_secs[set.screen_off] * 1000;
		if (!ms || (int32_t)(now - wake_t) <= ms) /* what a card has just ended has lit it after `now` */
			return 0;
#ifdef SIM
		sim_must((int32_t)(clock_ms() - wake_t) >= ms, "the light goes out too early");
#endif
		dim_to = set.backlight;
	}
	if (dim_to == 1 && (ticking.state & BEDSIDE) && usb_powered())
		return 0;
	if (now - t >= 40) {
		t = now;
		backlight_on((uint8_t)(dim_to = dim_to > 0 ? dim_to - 1 : 0));
		if (!dim_to) {
			dim_to = -1;
			dark = 1;
			lcd_sleep(1);
		}
	}
	return 1;
}

/* A press while the buttons are locked, or the end of that. In a pocket this happens all the time: a dark screen is lit only as
 * long as it takes to read, and it does not count as use. */
static void locked(void)
{
	int was = dark;
	uint32_t off = off_secs[set.screen_off] * 1000u;
	light_up();
	if (was && keys_lock && off)
		wake_t -= off - 3000;
	show_toast(keys_lock ? SAID("Hold \ue001 to unlock") : SAID("Unlocked"));
}

/* 1 = this press only woke the screen */
int wake(int k)
{
	int cancel = 0;
	if (k == KEY_NONE)
		return 0;
	if (ringing && !app) { /* any button ends the signal of ring_alone(), and does nothing else */
		chime_n = CHIME_END;
		ringing = guard_loud = 0;
		cancel = 1;
	}
	if (k == KEY_LOCKED) {
		locked();
		return 1;
	}
	hand_t = used_t = clock_ms();
	if ((uint8_t)*toast == 0xee) { /* the sign of a button, and what it does: no longer, once one is pressed */
		*toast = 0;
		title_line();
	}
	tele.last_key = (uint32_t)k;
	tele.keys++;
	tele.trail[tele.keys % 64][0] = (uint8_t)(np_open ? 100 : screen);
	tele.trail[tele.keys % 64][1] = (uint8_t)sel;
	if (fade < 20) { /* any key stops the sleep timer in its last seconds */
		sleep_i = 0;
		fade = 20;
		apply_volume();
		show_toast(SAID("Staying on"));
		cancel = 1;
	}
	/* In the dark the volume and the power menu work as always, and the player's keys on its own screen. What they do to the sound comes first:
	 * whoever presses Play then wants silence now. Meanwhile the panel wakes up, and ticks() switches the light on. */
	int was = dark, heard = k == KEY_VOLUP || k == KEY_VOLDN || (moving() && (k == KEY_PLAY || k == KEY_NEXT || k == KEY_PREV || k == KEY_FWD || k == KEY_RWD));
	if (was && heard && !cancel && (playing || on_air)) {
		lcd_sleep(0);
		lamp = 1;
		return 0;
	}
	light_up();
	if (k == KEY_LONG) {
		if (!ringing) /* that was to stop the alarm: clockapp.c */
			show_toast(SAID("Hold \ue001 to switch off")); /* as Play does it with other players */
		return 1;
	}
	return cancel || (was && !heard && k != KEY_POWER);
}

/* Counts the sleep timer down; the last 20 seconds fade the sound out. The player goes off only when nothing has to ring
 * any more, and no card is half formatted. */
void sleep_tick(void)
{
	uint32_t left = sleep_left(), mins = (left + 59999) / 60000;
	static uint32_t shown;
	int f = left >= 20000 || ringing ? 20 : (int)(left / 1000);
	if (!sleep_i)
		mins = 0;
	else if (!left && !ringing && app_busy != 2 && !(ticking.state & TIMER_RUNS)) {
		sleep_i = 0;
		settings_save();
		power_sleep(dark);
	}
	if (mins != shown) {
		shown = mins;
		ui_note[0] = 0;
		if (mins) {
			tr_num(ui_note, "_m", mins);
		}
		draw_status();
	}
	if (sleep_i && f != fade) {
		if (fade == 20) /* also when reading a big folder has skipped a second */
			show_toast(SAID("Any button: stay on"));
		fade = f;
		apply_volume();
	}
}

/* Left alone, the player switches itself off before the battery is empty. On USB power it need not. */
void idle_tick(uint32_t now)
{
	int32_t limit = idle_mins[set.idle_off] * 60000;
	if (!limit || sounding() || WALKING || (screen == S_REC && recapp_busy()) || busy_bt() || (battery_now & 1) || soak
	 || (ticking.state & (TIMER_RUNS | WATCH_RUNS)) || (app_works && FINDS)) { /* the names of 200,000 songs take a while */
		used_t = now;
	} else if ((int32_t)(now - used_t) > limit) {
		settings_save();
		power_sleep(dark);
	}
}

/* An empty battery cuts the power without notice. So a playing song's place is saved every five minutes, and a battery that reads low for
 * ten seconds on end is announced, and once more when it is nearly empty. */
void battery_tick(uint32_t now)
{
	static uint32_t t;
	static int low;
	int second = now - t >= 1000;
	if (battery_look() || (second && tape_on)) /* what is recorded makes a card fuller, and Storage shows how full it is */
		draw_status();
	if (!second)
		return;
	t = now;
	if (player_bell && !playing) { /* in a song it rings by itself */
		player_bell = 0;
		if (!on_air && chime_n < 0 && !(app && app->alone))
			chime_start(SND_GOAL);
	}
	if (now - save_t > 300000 || steps_late() || (pace.making && chime_n < 0 && !save_later())) { /* only what has changed is written */
		save_t = now;
		settings_save();
	}
	if (battery_now > 3 || (battery_now & 1)) {
		low = 0;
	} else if (low < 10 || (low > 10 && low <= 20 && battery_now < 2)) {
		if (++low == 10 || low > 20) {
			light_up();
			const struct said *s = low == 10 ? SAID("Battery low") : SAID("Charge it now");
			if (REG(CLOCK_CTL) & 2)
				s = SAID("Charge it: alarm set");
			show_toast(s);
		}
	} else if (low == 10 && !app_busy) { /* as in save_later() */
		low++;
		settings_last((int)REC->how);
	}
}

/* Endurance test: the player's screen stays on and the last chosen song and what follows it play on
 * and on, through whatever is connected; a pause (the jack was used) ends by itself.
 * It keeps out of the way for a minute after a button, so that the menus can be used. */
void soak_tick(uint32_t now)
{
	static uint32_t t;
	wake_t = now;
	sleep_i = 0;
	if (now - t < 2000 || (hand_t && now - hand_t < 60000))
		return;
	t = now;
	if (!playing && !req && play_name[0]) {
		play_request(play_dir, play_name, 0, 0);
	} else if (playing && (!np_open || dark)) {
		np_open = 1;
		if (dark)
			light_up();
		else
			draw_screen();
	} else if (playing && np_paused) {
		key_inject = KEY_PLAY;
	}
}

void do_power(void)
{
	int plays = on_air && !air_paused && !tape_on; /* a recording goes on */
	settings_save();
	if (APP_ALONE)
		app->key(KEY_POWER);
	if (plays) {
		radio_stop();
		guard_quiet();
	}
	powermenu();
	wake_t = clock_ms(); /* it has a time of its own: the light's begins anew */
	if (plays) {
		guard_settle();
		radio_start();
	}
	redraw();
}
