/* The cable: a charger, or a computer that wants the storages as drives. */
#include "shell.h"
#include "powermenu.h"
#include "recapp.h"
#include "tapes.h"
#include "trial.h"
#include "usbdev.h"

SHARED uint8_t offered = 1;

/* A computer at the cable wants the player in USB recovery: that is asked where the power menu is, for the same things have to be
 * silent meanwhile. It is the first that a dark screen shows. For its drives nobody is asked: they come unless something goes on that an
 * alarm would wait for, too. */
SELDOM void taken_over(void)
{
	if (usb_wish == USB_DRIVES) {
		int there = app && app_now == APP_USB; /* somebody has opened it already */
		usb_wish = there ? USB_SERVES : ringing ? USB_RINGS : recording() || tape_on ? USB_RECORDS : app_busy > 1 ? USB_WORKS : USB_SERVES;
		if (!there && usb_wish == USB_SERVES) {
			app_alone(APP_USB);
			if (screen == S_RADIO) { /* that is off now */
				app_quit();
				screen = S_HOME;
			}
		}
		return;
	}
	dark = dim_to = 0;
	do_power();
}

/* The player charges, and nobody has pressed a button for so many ms: a liquid shows how far that is (chargeapp.c). It is on Home soon; in a list, where
 * somebody may be reading, only when the light would go out otherwise. If it was dark until the cable went in, perhaps at night beside a bed, it is soon dark
 * again, without that: until somebody presses a button. 0 = it is not there */
static SELDOM const struct app *charges(uint32_t idle)
{
	uint32_t least = screen == S_HOME ? 10000u : set.screen_off == 1 ? 14500u : 30000u;
	int there = 1u << screen & (1u << S_HOME | 1u << S_MORE | 1u << S_MUSIC | 1u << S_SETTINGS), asleep = (int32_t)(pressed_t - lit_t) < 0;
	if (idle < least || !there || asleep || set.charge_dark || offered > 1 || dark || !usb_powered() || np_open || sounding() || tape_on || *toast)
		return 0;
	row_from(sel);
	app_begin(APP_CHARGE);
	if (!app)
		offered = 2;
	return app;
}

/* A cable has gone in, and there is a computer at its other end: is something to be copied? That is asked once, and only where it does not
 * get in the way of anything. */
SELDOM void cable_tick(void)
{
	if (!usb_powered() && !USB_IS_ON)
		offered = 0;
	if (plugs_new() || ringing || open_app || to_copy) /* the rings of light come first; or a new start is about to come, and asks then */
		return;
	if (offered || !usb_host()) {
		charges(clock_ms() - wake_t);
		return;
	}
	offered = 1;
	if (APP_ALONE || app_busy || on_air || trial_on)
		return;
	int locked = keys_lock;
	dark = dim_to = 0; /* what it had on show does not come up first */
	light_up();
	keys_lock = 0;
	battery_look(); /* it charges */
	if (!power_choose(P_COPY)) {
		browse = MUSIC;
		app_alone(APP_USB);
		return;
	}
	keys_lock = locked;
	if (!charges(~0u))
		redraw();
}
