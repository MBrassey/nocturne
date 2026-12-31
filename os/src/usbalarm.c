/* Copy files: an alarm, or the timer, rings on its page, and the computer does not notice anything. For the Clock would have to take the place of
 * the program that serves the drives. This is read before they are there, to behind one of their pages (link.ld). When something rings nothing has to
 * be read any more, and the sound gets the memory of another page for as long as it lasts (usb_lend()). See usbalarm.h. */
#define NO_SIGNS
#include "app.h"
#include "figures.h"
#include "keys.h"
#include "ringing.h"
#include "usbalarm.h"
#include "usbdev.h"
#include "usbdisk.h"

uint8_t alarm_rings, alarm_rang;
static int minute, was_locked;
static uint32_t ring_t, free_t; /* when it began, and when no button was down last, or, in the end, when one was */

enum { EARLY_MS = 1500, PRESS_MS = 50, FREE_MS = 250, LONGEST_MS = 180000 };

static void over(int nobody)
{
	settled(minute, nobody && SNOOZED(REG(CLOCK_ALARM)) < 20, nobody);
	alarm_rang |= (uint8_t)what;
	chime_n = CHIME_END;
	guard_loud = guard_free = 0;
	alarm_rings = RINGS_OUT;
	free_t = clock_ms();
}

static void back_to_page(void)
{
	usb_lend(0);
	guard_loud = guard_free = 0;
	keys_lock = was_locked;
	ringing = alarm_rings = 0;
}

void alarm_close(void)
{
	if (alarm_rings) {
		chime(1);
		back_to_page();
	}
	if (ticking.state & (ALARM_MISSED | TIMER_RANG)) /* it tells that, too */
		app_alone(APP_CLOCK);
}

int alarm_key(void)
{
	if (usb_wish >= USB_ASKS) { /* it was no button, but USB recovery: that has to be silent. This goes on if somebody says no */
		chime(1);
		back_to_page();
	} else if (alarm_rings == RINGS_NOW && clock_ms() - ring_t > EARLY_MS) { /* or it was meant for something else */
		over(0);
	}
	return alarm_rings;
}

int alarm_tick(void)
{
	static uint8_t shown;
	uint32_t now = clock_ms(), t = now - ring_t;
	int was = minute, news = shown != alarm_rings, down = keys_down();
	shown = alarm_rings;
	minute = clock_now();
	if (!alarm_rings) {
		int r = alarm_look() & RINGS;
		if (!r || !usb_lend(1))
			return news;
		what = r & RING_ALARM;
		usb_alone(1); /* the next line may wait for a moment */
		find_way();
		guard_loud = was_loud;
		guard_free = 1;
		was_locked = keys_lock;
		keys_lock = 0;
		ringing = RINGING;
		alarm_rings = RINGS_NOW;
		ring_t = free_t = clock_ms();
	} else if (alarm_rings == RINGS_OUT) {
		if (down || chime_n >= 0)
			free_t = now;
		else if (now - free_t > FREE_MS) /* only then: letting go of a button is a key, too */
			back_to_page();
	} else {
		app_awake();
		if (chime_n < 0)
			sing();
		guard_loud |= t > 30000;
		audio_volume(loudness(t));
		if (!down)
			free_t = now;
		else if (now - free_t > PRESS_MS)
			alarm_key();
		if (t > LONGEST_MS && alarm_rings == RINGS_NOW)
			over(1);
	}
	return news || minute != was;
}

void alarm_scene(void)
{
	char s[12];
	paper = (T->bg >> 5 & 63) > (T->text >> 5 & 63);
	ui_status(what ? "Alarm" : "Timer", T->text);
	if (what) {
		time_big(minute, 46, 41, 0);
	} else {
		time_str(s, ticking.length);
		figures_in(s, 122, 46, 172, 0);
	}
	ui_button(-3, KEY_Y, &k_play, what ? "Alarm off" : "Timer off"); /* a mere "Stop" seems to be about the copying */
}
