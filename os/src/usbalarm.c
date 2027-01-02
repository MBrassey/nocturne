/* Copy files: an alarm, or the timer, rings on its page, and the computer does not notice anything. For ringapp.c would have to take the place of
 * the program that serves the drives. This is read before they are there, and lies behind their pages (link.ld). When something rings nothing has to
 * be read any more, and the sound gets the memory of one of the pages for as long as it lasts (usb_lend()). See usbalarm.h. */
#define NO_SIGNS
#define NO_TIME
#include "app.h"
#include "bt.h"
#include "figures.h"
#include "guard.h"
#include "keys.h"
#include "alarms.h"
#include "tunes.h"
#include "usbalarm.h"
#include "usbdev.h"
#include "usbdisk.h"

uint8_t alarm_rings, alarm_rang, alarm_missed;
static struct ahead *w; /* what rings; 0 = the timer */
static int minute, was_locked;
static uint8_t naps;    /* so often in a row nobody was there */
static uint32_t ring_t; /* when it began */
static uint32_t hold_t; /* since then Back or Play is held */
static uint32_t free_t; /* when no button was down last; 0: one is since before it rang, as under a pillow, and is no answer. Once it is over: when one was */

enum { PRESS_MS = 50, FREE_MS = 250 };

static struct ahead *first_one(void)
{
	struct ahead *b = ahead;
	for (struct ahead *a = b; a < ahead + AHEAD; a++)
		b = a->at < b->at ? a : b;
	return b;
}

/* As settle() in alarms.h, but there is no file now. */
static void over(int later, int nobody)
{
	uint32_t is = moment();
	if (w) {
		naps = (uint8_t)(later && nobody ? naps + 1 : 0); /* the next one has its own */
		*ahead = *w;
		w = ahead;
		for (struct ahead *a = w; a < ahead + AHEAD; a++)
			if (a->at <= is)
				a->at = a->days ? a->at + A_WEEK : NEVER;
		w->at = NEVER;
		if (later)
			w->at = nearest(is) + w->rest;
		else if (nobody)
			alarm_missed = (uint8_t)(w->number + 1);
		w = first_one();
		alarm_is(w->at, w->vol, w->days);
		alarm_rang = 1;
	} else {
		ticking.state = (uint8_t)((ticking.state & ~TIMER_RUNS) | (nobody ? TIMER_RANG : 0));
	}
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
	if (alarm_missed || (ticking.state & TIMER_RANG)) /* it tells that, too */
		app_alone(alarm_missed ? APP_RING : APP_CLOCK);
}

int alarm_key(void)
{
	if (usb_wish >= USB_ASKS) { /* it was no button, but USB recovery: that has to be silent. This goes on if somebody says no */
		chime(1);
		back_to_page();
	} else if (alarm_rings == RINGS_NOW && free_t && clock_ms() - ring_t > EARLY_MS) {
		over(1, 0);
	}
	return alarm_rings;
}

static void begin(int r)
{
	w = r & RING_ALARM ? first_one() : 0;
	usb_alone(1); /* the next line may wait for a moment */
	guard_settle();
	guard_loud = guard_free = 1;
	was_locked = keys_lock;
	keys_lock = 0;
	ringing = RINGING;
	alarm_rings = RINGS_NOW;
	ring_t = hold_t = clock_ms();
	free_t = 0;
}

static void goes_on(uint32_t now, int down)
{
	uint32_t t = now - ring_t, rise = w ? RISE(w) * 1000u : 0;
	int off = held();
	app_awake();
	if (chime_n < 0)
		sing(w ? TUNE(w) : TIME_IS_UP);
	audio_volume(for_ears(level(w ? w->vol : 24, t, rise)));
	if (!down)
		free_t = now;
	if (!off || !free_t)
		hold_t = now;
	if (now - hold_t > HOLD_MS)
		over(0, 0);
	else if (t > LONGEST_MS + rise)
		over(naps < NAPS_MOST, 1);
	else if (!off && free_t && now - free_t > PRESS_MS)
		alarm_key();
}

int alarm_tick(void)
{
	static uint8_t shown;
	uint32_t now = clock_ms();
	int was = minute, news = shown != alarm_rings, down = keys_down();
	shown = alarm_rings;
	minute = clock_now();
	if (!alarm_rings) {
		int r = alarm_look() & RINGS;
		if (!r || !usb_lend(1))
			return news;
		begin(r);
	} else if (alarm_rings == RINGS_OUT) {
		if (down || chime_n >= 0)
			free_t = now;
		else if (now - free_t > FREE_MS) /* only then: letting go of a button is a key, too */
			back_to_page();
	} else {
		goes_on(now, down);
	}
	return news || minute != was;
}

void alarm_scene(void)
{
	char s[12];
	const char *half = w ? clock_half(minute) : "";
	paper = on_paper();
	ui_status(tr_copy(w ? "Alarm" : "Timer"), T->text); /* tr() does not know the texts of this place for its own */
	int y = 50, high = 34; /* below stands how the copying goes */
	if (w) {
		clock_str(s, minute);
		ui_center(21, &f_body, tr_copy("Any button: later"), T->text);
		y = 56, high = 28;
	} else {
		time_str(s, ticking.length);
	}
	int end = figures_in(s, *half ? 102 : 122, y, high * 4, 0) >> 4;
	g_text(&f_body, end - 1, y + high / 2 - 16, tr(half), T->dim); /* this one is a text of the system */
	ui_center(142, &f_body, tr_copy(w ? "Hold \ue001 Off" : "Press any button"), T->text);
}
