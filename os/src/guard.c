/* Speaker gate + jack guard hardware glue. The policy lives in route.c.
 * The pin of the speaker's amplifier is the original music program's. */
#include "guard.h"
#include "alarm.h"
#include "bt.h"
#include "hw.h"
#include "keys.h"
#include "lcd.h" /* clock_ms() */
#include "player.h"

#define LADDER    REG(0xc0010064)

int jack_guard = 1, guard_free, guard_loud;
static struct route rt;
static int gate = -1, latched, bt, bt_lost, hush; /* hush: silent on purpose, the speaker stays armed */
static uint32_t pulled; /* when the headphones went last; 0 = a sound was asked for since */

static void spk_gate(int on)
{
	if (on == gate)
		return;
	gate = on;
	PAD_CFG(PIN_SPEAKER) |= 0x40;
	uint32_t others = GPIO_OUT(PIN_SPEAKER) & ~GPIO_BIT(PIN_SPEAKER);
	GPIO_OUT(PIN_SPEAKER) = on ? others | GPIO_BIT(PIN_SPEAKER) : others;
}

/* as the jack and the last Play have it */
static void set_gate(void)
{
	spk_gate(guard_loud || (!bt && !hush && route_gate(&rt)));
}

void guard_off(void)
{
	rt.armed = 0;
	spk_gate(0);
}

AT_START void guard_init(void)
{
	route_reset(&rt);
	gate = -1;
	spk_gate(0);
	latched = ROUTE_EV_NONE;
}

/* Bluetooth connected: speaker stays off and the jack is ignored. Losing it pauses, as unplugging does.
 * Reads the link itself so that no missed message and no busy screen can leave the route behind. */
static void follow_bt(void)
{
	bt_poll();
	int on = bt_state == BT_CONNECTED;
	if (on == bt)
		return;
	guard_off();
	latched = ROUTE_EV_NONE;
	bt = on;
	bt_lost = !on;
}

void guard_look(void)
{
	static uint32_t t;
	if (t == clock_ms())
		return;
	t = clock_ms();
	keys_look(t); /* they are on the same wire */
	int e = route_sample(&rt, LADDER, t);
	set_gate();
	if (e == ROUTE_EV_REMOVED)
		pulled = rt.since;
	if (e != ROUTE_EV_NONE && !bt)
		latched = e;
}

void guard_poll(void)
{
	follow_bt();
	guard_look();
}

int guard_settle(void)
{
	uint32_t t0 = clock_ms(), held = t0, now;
	hush = 0; /* sound is about to begin */
	guard_poll();
	while (now = clock_ms(), !rt.firm && now - held < 400 && now - t0 < 3000) {
		if (rt.cls == RC_OTHER)
			held = now;
		player_fill(); /* another song may be playing */
		delay(1);
		guard_poll();
	}
	return rt.jack;
}

void guard_user_play(void)
{
	int jack = guard_settle();
	if (bt_away && !guard_free) {
		if (jack != JACK_PHONES) {
			bt_lost = 1; /* a Play must not end up on the speaker while the headphones are awaited */
			guard_off();
			return;
		}
		bt_stop(); /* plugged-in headphones take over */
	}
	bt_lost = 0;
	latched = ROUTE_EV_NONE; /* jack changes before this Play are already reflected in the state */
	if (!bt)
		route_arm(&rt);
	/* Once headphones have been pulled out, only a button pressed after that opens the speaker. Play is told when it is let go, and what it starts may
	 * read a list first: if they went after it had gone down, it was meant for them. (That button, and the jack, may have been seen 100 ms late.)
	 * And a film that follows another one, or a song after an alarm, begins without any */
	if (pulled && (int32_t)(pulled + 100 - starter_t) <= 0)
		pulled = 0;
	if (pulled && !guard_free)
		guard_off();
	else
		set_gate();
}

int guard_take_event(void)
{
	int e = latched;
	latched = ROUTE_EV_NONE;
	return e;
}

/* Guard OFF = player behaves as before the guard: jack changes never pause. The speaker
 * interlock still applies (route_gate), so after an unplug playback continues unheard until
 * the user pauses and presses Play again on the empty jack. */
int guard_must_pause(void)
{
	if (bt || ringing) /* an alarm goes on in any case, first unheard, then out loud: clockapp.c */
		return 0;
	if (bt_lost)
		return 1; /* never carry on out loud after the headphones dropped out */
	if (!jack_guard)
		return 0;
	if (latched != ROUTE_EV_NONE)
		return 1;
	return !(rt.jack == JACK_PHONES || (rt.jack == JACK_EMPTY && rt.armed));
}

void guard_quiet(void)
{
	hush = 1;
	spk_gate(0);
}

int guard_heard(void)
{
	return bt || route_audible(&rt);
}

int guard_jack(void)
{
	return rt.jack;
}

int guard_lost(void) { return bt_lost; }
