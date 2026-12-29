/* POWER screen, opened by holding Back ~2 s anywhere (KEY_POWER). Cancel returns to the
 * caller, which redraws its own screen. Every confirmed action first finalizes an active
 * recording and silences audio, so no WAV is left without a valid header. */
#include "powermenu.h"
#include "player.h"
#include "power.h"
#include "ui.h"
#include "keys.h"
#include "audio.h"
#include "guard.h"
#include "recorder.h"
#include "crash.h"
#include "bt.h"

#define IDLE_MS 30000 /* opened by accident, in a pocket: goes away by itself */

static int sel, bar;
static const char *big, *l1, *l2, *l3;

static void scene_menu(void)
{
	g_grad(T->bg, T->bg2);
	ui_status("Power", T->dim);
	ui_mark(ROW_Y0 + sel * ROW_H);
	ui_row(ROW_Y0, &s_power, "Power off", "", !sel);
	ui_row(ROW_Y0 + ROW_H, &s_back, "Cancel", "", sel);
	if (rec_active())
		ui_center(80, &f_body, "Recording is saved", T->dim);
}

static void scene_message(void)
{
	g_grad(T->bg, T->bg2);
	ui_center(50, &f_bold, big, T->accent);
	ui_center(84, &f_body, l1, T->text);
	ui_center(100, &f_body, l2, T->dim);
	ui_center(138, &f_body, l3, T->dim);
	g_rrect((LCD_W - bar) / 2, 76, bar, 3, 1, T->accent);
}

static void message(const char *a, const char *b, const char *c, const char *d)
{
	big = a;
	l1 = b;
	l2 = c;
	l3 = d;
	bar = 0;
	gfx_paint(scene_message, 0, LCD_H);
}

static void safe_stop(void)
{
	if (rec_active())
		rec_stop();
	player_end();
	audio_halt();
	guard_off();
}

/* Shrinking accent bar + backlight fade: ~0.8 s */
static void goodbye(void)
{
	message("Goodbye", "", "", "");
	for (bar = LCD_W - 24; bar >= 0; bar -= 8) {
		gfx_paint(scene_message, 76, 3);
		delay(35);
	}
	bar = 0;
	for (int b = 7; b >= 1; b--) {
		backlight_on((uint8_t)b);
		delay(40);
	}
}

void power_sleep(void)
{
	safe_stop();
	last_save(OFF);
	goodbye();
	bt_power(0); /* left on, the module feeds the switched-off player through its data pins */
	backlight_on(0);
	power_off();
	power_restart(); /* it did not work: better on than neither */
}

void power_leave(int usb)
{
	safe_stop();
	last_save(usb ? RECOVERY : ORIGINAL);
	message(usb ? "USB recovery" : "Restarting", usb ? "" : "Original system", "", "");
	bt_power(0); /* the sound is for the player's own speaker */
	if (usb) {
		chime_start(SND_RECOVERY);
		while (chime())
			;
		power_reboot_adfu();
	}
	delay(400);
	power_reboot_stock();
}

int powermenu(void)
{
	uint32_t t0 = clock_ms();
	sel = 0;
	gfx_paint(scene_menu, 0, LCD_H);
	while (clock_ms() - t0 < IDLE_MS) {
		switch (keys_poll()) {
		case KEY_MENU:
		case KEY_DOWN:
			sel = !sel;
			t0 = clock_ms();
			gfx_paint(scene_menu, ROW_Y0, 2 * ROW_H);
			break;
		case KEY_PLAY:
		case KEY_NEXT:
			if (!sel)
				power_sleep();
			return 0;
		case KEY_BACK:
		case KEY_PREV:
			return 0;
		default:
			if (rec_active() && !rec_paused())
				rec_pump(); /* keep a running recording draining while the menu is open */
			else
				delay(2);
		}
	}
	return 0;
}
