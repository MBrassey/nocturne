/* POWER screen, opened by holding Back ~2 s anywhere (KEY_POWER), or by a computer (usbdev.h). The last row returns to
 * the caller, which redraws its own screen. Every confirmed action first finalizes an active
 * recording and silences audio, so no WAV is left without a valid header. */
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
	static const struct { const struct icon *icon; const char *name; } row[P_ALL] = { { &s_power, "Power off" }, { &s_lock, "Lock buttons" }, { &s_back, "Stay on" },
		{ &s_folder, "Copy files" }, { &s_bolt, "Just charge" } };
	style_backdrop(0, CALM);
	ui_status(from ? "Computer" : "Power", T->dim);
	ui_mark(ROW_Y0 + sel * ROW_H);
	for (int i = 0; i < rows; i++)
		ui_row(ROW_Y0 + i * ROW_H, row[from + i].icon, row[from + i].name, "", sel == i);
	ui_below(rows, sel ? &i_battery : &i_folder, from ? sel ? "Use the player while it charges" : "From your computer onto this player"
		: sel == P_LOCK ? "Good for a pocket. Hold \ue001 to unlock" : sel == P_STAY ? "Nothing happens"
		: recording() || tape_on ? "The recording is saved first" : ticking.state & TIMER_RUNS ? "The timer stops" : "Hold \ue002 to switch it on again", 0, 0);
}

#define BAR_Y 118 /* how much time there is to say no */
static void scene_message(void)
{
	style_backdrop(0, CALM);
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

/* The last thing of all, whichever way it ends: what still waits in memory for the built-in storage is written, and after something was refused
 * everything is put in order (nand.h) */
static void store_rests(void)
{
	nand_lend(0);
	if (nand_closed() && player_start_code())
		nand_aside();
}

static void scene_goodbye(void)
{
	style_backdrop(0, CALM);
	ui_center(72, &f_bold, "Goodbye", T->text);
}

/* a word, and then the light goes out: 0.8 s */
static void goodbye(void)
{
	gfx_paint(scene_goodbye, 0, LCD_H);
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
		if (keys_poll() == KEY_BACK)
			return 0;
		if (usb_powered())
			return 1;
		delay(2);
	}
	return 0;
}

int power_leave(int usb)
{
	if (usb && !cable_in())
		return 0;
	safe_stop();
	if (!usb)
		message(&i_gear, "Restarting", "Original system", 0);
	else if (!trial_on) /* after a test the last picture stays, for tools/shot.py */
		message(&i_usb, "USB recovery", "Start the installer on the computer. Unplug to go back.", 0);
	settings_last(usb ? RECOVERY : ORIGINAL);
	bt_power(0); /* the sound is for the player's own speaker */
	if (usb) {
		chime_play(SND_RECOVERY);
		if (trial_on && player_start_code())
			trial_storage();
		store_rests();
		power_recovery();
	}
	store_rests();
	delay(400);
	power_reboot_stock();
}

/* A computer wants the player in USB recovery: so it goes there, unless somebody says no in time. */
static void taken(void)
{
	uint32_t t0 = clock_ms(), t;
	int locked = keys_lock;
	keys_lock = 0;
	message(&i_usb, "USB recovery", "The computer does the rest", "Not now");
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
	keys_lock = locked;
	usb_wish = USB_REFUSED;
}

void power_repair(uint32_t again)
{
	safe_stop();
	message(&i_folder, "One moment", "The player checks its storage", 0);
	settings_last(REPAIRED);
	bt_power(0);
	store_rests();
	REC->fault[1] = again;
	delay(400);
	power_restart();
}

int power_choose(int first)
{
	uint32_t t0 = clock_ms();
	int k;
	from = first;
	rows = first ? P_ALL - P_COPY : P_ROWS;
	sel = 0;
	ui_hush();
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

int powermenu(void)
{
	int row = power_choose(P_OFF);
	if (row == P_OFF)
		power_sleep(0);
	if (row == P_LOCK) {
		keys_lock = 1;
		key_inject = KEY_LOCKED; /* the screen we return to says so */
	}
	if (usb_wish >= USB_ASKS)
		taken();
	return 0;
}
