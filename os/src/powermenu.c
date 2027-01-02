/* POWER screen, opened by holding Back ~2 s anywhere (KEY_POWER), or by a computer (usbdev.h). The last row returns to
 * the caller, which redraws its own screen. Every confirmed action first finalizes an active
 * recording and silences audio, so no WAV is left without a valid header. */
#include <string.h>
#include "powermenu.h"
#include "app.h"
#include "chime.h"
#include "player.h"
#include "power.h"
#include "settings.h"
#include "style.h"
#include "nand.h"
#include "ui.h"
#include "keys.h"
#include "lang.h"
#include "audio.h"
#include "guard.h"
#include "recorder.h"
#include "recapp.h"
#include "crash.h"
#include "bt.h"
#include "radio.h"
#include "alarm.h"
#include "tapes.h"
#include "usbdev.h"
#include "trial.h"

#define IDLE_MS  30000  /* opened by accident, in a pocket: goes away by itself */
#define CABLE_MS 120000 /* to get one */
#define TAKEN_MS 4000   /* to say no */
#define COPY_MS  12000  /* to choose something else than charging */

static int from, rows, sel, bar; /* from: the first row on show */
static const struct icon *sign;
static const char *head, *text, *back;

static void scene_menu(void)
{
	static const struct { const struct icon *icon; const char *name; } row[P_ALL] = {
		{ &s_power, "Power off" }, { &s_lock, "Lock buttons" }, { &s_back, "Stay on" }, { &s_folder, "Copy files" }, { &s_bolt, "Just charge" } };
	style_backdrop(0, CALM);
	ui_status(from ? "Computer" : "Power", T->dim);
	ui_mark(ROW_Y0 + sel * ROW_H);
	for (int i = 0; i < rows; i++)
		ui_row(ROW_Y0 + i * ROW_H, row[from + i].icon, row[from + i].name, "", sel == i);
	int y = ui_below(rows, sel ? &i_battery : &i_folder, from || sel == P_STAY ? "" : sel == P_LOCK ? "Hold \ue001 to unlock"
		: recording() || tape_on ? "The recording is saved first" : ticking.state & TIMER_RUNS ? "The timer stops" : "Hold \ue002 to switch it on again", 0, 0);
	if (y && !from)
		g_large(row[sel].icon, (LCD_W - 28) / 2, y - 14, 28, T->accent);
}

#define BAR_Y 118 /* how much time there is to say no */
static void scene_message(void)
{
	style_backdrop(0, CALM);
	if (back) {
		FIT_LINES(text, 2);
	}
	ui_page(back ? 40 : 70 - 8 * ui_lines(0, text, -1), sign, head, text);
	g_rrect((LCD_W - bar) / 2, BAR_Y, bar, 3, 1, T->accent);
	if (back)
		ui_button(0, KEY_Y, &k_back, back);
}

/* b: what the button Back does, if there is an answer to give */
static void message(const struct icon *s, const char *h, const char *t, const char *b)
{
	sign = s;
	head = h;
	text = t;
	back = b;
	bar = 0;
	lang_power(1);
	gfx_paint(scene_message, 0, LCD_H);
}

/* A key, or a moment for what goes on meanwhile: the music, and recordings */
static int look(void)
{
	int k = keys_poll();
	if (k == KEY_NONE) {
		if (recording())
			rec_pump();
		player_fill();
		delay(2);
	}
	return k;
}

static void safe_stop(void)
{
	if (recording())
		rec_stop();
	player_end();
	if (radio_state != RADIO_OFF)
		radio_stop();
	app_quit();
	audio_halt();
	guard_off();
}

/* The last thing of all, whichever way it ends: what still waits in memory for the built-in storage is written, after something was refused
 * everything is put in order, and the next start has nothing left to write (nand.h) */
void store_rests(void)
{
	nand_lend(0);
	nand_leave();
	if (nand_ails() && player_start_code()) {
		nand_aside();
		nand_leave();
	}
}

static void scene_goodbye(void)
{
	style_backdrop(0, CALM);
	ui_center(72, &f_bold, "Goodbye", T->text);
}

/* As on an old television: the whole picture draws together to the line that lies across it (assets/wallpaper.png), the brighter the less there is
 * of it. Its light gathers on that line from the middle on, and then the line draws together, too. bar: for how long already, in ms */
#define LINE_Y  82
#define SAID_MS 230
#define CLOSED  181 /* its square is 1 << 15 */
#define GONE    (CLOSED + 128)
AT_LIGHT static void scene_closing(void)
{
	int left = (1 << 15) - bar * bar, more = GONE - bar, half = left > 0 ? bar - CLOSED + LCD_W / 2 : more * more >> 8;
	for (int y = g_y0; y < g_y1; y++)
		memset(g_line(y), 0, LCD_W * 2);
	for (int y = 0; left > 0 && y < LCD_H; y++) {
		uint16_t *to = g_line(LINE_Y + ((y - LINE_Y) * left >> 15)), *row = held_row(y);
		for (int x = 0; to && x < LCD_W; x++)
			to[x] |= row[x];
	}
	uint32_t light = (uint32_t)(bar * bar) / 304; /* up to 108: more would be more than white */
	for (int y = g_y0; left > 0 && y < g_y1; y++)
		for (uint16_t *p = g_line(y), *end = p + LCD_W; p < end; p++)
			if (*p)
				*p = brighter(*p, light);
	if (half > 0) {
		g_lit(LCD_W / 2 - half, LINE_Y - 1, 2 * half, 2, 1, T->accent, 1);
		g_rrect(LCD_W / 2 - half, LINE_Y - 1, 2 * half, 2, 1, 0xffff);
	}
}

AT_LIGHT static void light_out(uint32_t said)
{
	hold_picture(scene_goodbye);
	while (clock_ms() - said < SAID_MS)
		delay(1);
	for (said = clock_ms(); (bar = (int)(clock_ms() - said)) < GONE; delay(1))
		gfx_paint(scene_closing, 0, LCD_H);
	backlight_on(0); /* at once: to switch Bluetooth off may take a while */
}

/* a word, and then the light goes out: 0.55 s */
static void goodbye(void)
{
	lang_power(1);
	uint32_t t = clock_ms();
	gfx_paint(scene_goodbye, 0, LCD_H);
	if (player_light()) {
		light_out(t);
		return;
	}
	delay(400);
	for (int b = 7; b >= 1; b--) {
		backlight_on((uint8_t)b);
		delay(60);
	}
}

void power_sleep(int quiet)
{
	safe_stop();
	int due = nand_due(); /* then saving can take ten seconds: only when the display is dark, and nobody waits for it */
	if (!due)
		settings_last(OFF);
	if (!quiet)
		goodbye();
	bt_power(0); /* left on, the module feeds the switched-off player through its data pins */
	backlight_on(0);
	if (due) {
		if (!battery_weak())
			nand_tidy(0);
		settings_last(OFF);
	}
	store_rests();
	power_off();
}

/* The installer's side of the cable must be in: without USB power there is no USB recovery, only a restart. */
static int cable_in(void)
{
	uint32_t t0 = clock_ms();
	if (usb_powered())
		return 1;
	message(&i_usb, "Plug it in", "Connect the player to the computer", "Not now");
	while (clock_ms() - t0 < CABLE_MS && !(alarm_look() & RINGS)) {
		if (look() == KEY_BACK)
			return 0;
		if (usb_powered())
			return 1;
	}
	return 0;
}

/* What a trial does at its end comes to where the programs are (AT_TRIAL in hw.h) */
static __attribute__((noinline)) int trial_code(void)
{
	return player_start_code() && app_place("NOCTRIALCOD");
}

int power_leave(int usb)
{
	if (usb && !cable_in()) {
		lang_power(0);
		return 0;
	}
	safe_stop();
	if (!usb)
		message(&i_gear, "Restarting", "Original system", 0);
	else if (!trial_on) /* after a test the last picture stays, for tools/shot.py */
		message(&i_usb, "USB recovery", "Start the installer on the computer. Unplug to go back", 0);
	settings_last(usb ? RECOVERY : ORIGINAL);
	bt_power(0); /* the sound is for the player's own speaker */
	if (usb) {
		chime_play(SND_RECOVERY);
		if (trial_on && trial_code())
			trial_storage();
		store_rests();
		power_recovery();
	}
	store_rests();
	delay(400);
	power_into(ORIGINAL);
}

/* A computer wants the player in USB recovery: so it goes there, unless somebody says no in time. */
static void taken(void)
{
	uint32_t t0 = clock_ms(), t;
	int locked = keys_lock;
	keys_lock = 0;
	message(&i_usb, "USB recovery", "The computer does the rest", "Not now");
	keys_anew();
	recapp_light();
	for (int k = KEY_NONE; usb_powered() && k != KEY_BACK && k != KEY_POWER; k = look()) {
		t = clock_ms() - t0;
		if (usb_wish == USB_INSISTS || t >= TAKEN_MS) {
			power_leave(1); /* it comes back if the cable was pulled out */
		} else {
			bar = (int)((LCD_W - 24) * (TAKEN_MS - t) / TAKEN_MS);
			gfx_paint(scene_message, BAR_Y, 3);
		}
	}
	keys_anew();
	keys_lock = locked;
	usb_wish = USB_REFUSED;
}

void power_repair(int unseen)
{
	safe_stop();
	if (!unseen)
		message(&i_folder, "One moment", "The player checks its storage", 0);
	settings_last(REPAIRED);
	bt_power(0);
	store_rests();
	if (unseen)
		REC->fault[1] |= IN_THE_DARK;
	delay(400);
	power_restart();
}

static int choose(int first)
{
	uint32_t t0 = clock_ms();
	int k;
	from = first;
	rows = first ? P_ALL - P_COPY : P_ROWS;
	sel = 0;
	ui_hush();
	g_over = 0;
	if (usb_wish < USB_DRIVES)
		gfx_paint(scene_menu, 0, LCD_H);
	while (clock_ms() - t0 < (from ? COPY_MS : IDLE_MS) && !(alarm_look() & RINGS) && usb_wish < USB_DRIVES && (!from || usb_powered())) {
		switch (k = look()) {
		case KEY_MENU:
		case KEY_DOWN:
			sel = (sel + (k == KEY_DOWN ? 1 : rows - 1)) % rows;
			t0 = clock_ms();
			gfx_paint(scene_menu, ROW_Y0 - GLOW, LCD_H);
			break;
		case KEY_PLAY: /* not Next, too, as in a list: that may still be meant for a song or a page */
			return sel;
		case KEY_BACK:
		case KEY_PREV:
			return -1;
		}
	}
	return -1;
}

int power_choose(int first)
{
	lang_power(1);
	keys_anew(); /* the cable may have brought it, and it may go by itself */
	int row = choose(first);
	keys_anew();
	lang_power(0);
	return row;
}

int powermenu(void)
{
	int row = power_choose(P_OFF);
	if (row == P_OFF)
		power_sleep(0);
	if (row == P_LOCK) {
		keys_lock = 1;
		key_inject = KEY_LOCKED; /* the screen we return to says so */
	}
	if (usb_wish >= USB_ASKS) {
		taken();
		lang_power(0);
	}
	return 0;
}
