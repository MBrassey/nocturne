/* What rings, how loud, and what becomes of the alarm afterwards: for the Clock, and for the page of Copy files (usbalarm.c), where the Clock cannot be
 * opened. */
#ifndef A02_RINGING_H
#define A02_RINGING_H
#include "alarm.h"
#include "audio.h"
#include "bt.h"
#include "chime.h"
#include "figures.h"
#include "guard.h"
#include "power.h"
#include "settings.h"

static int what;     /* 1 = the alarm, 0 = the timer */
static int was_loud; /* the loudspeaker is to be heard */
static int changed;  /* since the Clock's file was written */
enum { OWN_SONG = 3 }; /* the last of the sounds */

/* the time that was chosen, however often it has been put off */
static int alarm_time(void)
{
	uint32_t at = REG(CLOCK_ALARM);
	return REG(CLOCK_BITS) & ALARM_KNOWN ? (minute_of(at) - SNOOZED(at) + 1440) % 1440 : 7 * 60;
}

/* a register that goes on while the player is off */
#define keep(reg, v) keep_at((reg) - RTC_BASE, v)
static SMALL void keep_at(uint32_t at, uint32_t v)
{
	lasting(RTC_BASE + at, v);
	rtc_keep();
}

/* steps: so often it has been put off by SNOOZE_STEP */
static void alarm_set(int at, int steps, int on)
{
	uint32_t ctl = REG(CLOCK_CTL) & ~3u;
	at = (at + steps * SNOOZE_STEP) % 1440;
	keep(CLOCK_CTL, ctl & ~16u);
	keep(CLOCK_ALARM, (uint32_t)(at / 60 << 16 | at % 60 << 8 | steps));
	keep(CLOCK_DAY, 0);
	keep(CLOCK_BITS, REG(CLOCK_BITS) | ALARM_KNOWN);
	keep(CLOCK_CTL, ctl | 1 | (uint32_t)on << 1);
	for (int n = 0; n < 1100 && REG(CLOCK_TIME) == REG(CLOCK_ALARM); n++) /* tomorrow, not now */
		delay(1);
	alarm_arm();
	changed = 1;
}

/* It has been answered, or nobody did. later: it is to ring once more in 8 to 10 minutes. Returns whether it will */
static int settled(int minute, int later, int nobody)
{
	int base = alarm_time(), steps = ((minute - base + 1440) % 1440 + 10) / SNOOZE_STEP;
	later = later && what && steps < 60;
	if (!what)
		ticking.state = (uint8_t)((ticking.state & ~TIMER_RUNS) | (nobody ? TIMER_RANG : 0));
	else
		alarm_set(base, later ? steps : 0, later || ALARM(ALARM_DAYS) != ONE_DAY);
	if (what && nobody && !later)
		ticking.state |= ALARM_MISSED;
	return later;
}

/* Notes and how long they are, in units of so many pieces of sound each: chime.c */
#define N(note, units) (((note) - 56) << 3 | ((units) - 1))
static const uint8_t notes[] = {
	/* the beginning of Chopin's Nocturne op. 9 no. 2 */
	N(58, 1), N(67, 4), N(65, 1), N(67, 1), N(65, 3), N(63, 2), N(58, 1), N(67, 2), N(60, 1), N(72, 2), N(67, 1), N(70, 3),
	N(68, 2), N(67, 1), N(65, 3), N(67, 2), N(62, 1), N(63, 3), N(60, 8),
	/* the bells of Westminster at the full hour */
	N(65, 2), N(69, 2), N(67, 2), N(60, 4), N(65, 2), N(67, 2), N(69, 2), N(65, 4), N(69, 2), N(65, 2), N(67, 2), N(60, 4),
	N(60, 2), N(67, 2), N(69, 2), N(65, 8),
	N(74, 1), N(74, 1), N(74, 1), N(74, 6),  /* a signal */
	N(63, 1), N(67, 1), N(70, 1), N(75, 6) }; /* and the timer's */
static const uint8_t tunes[][2] = { { 0, 6 }, { 19, 7 }, { 35, 3 }, { 39, 3 }, { sizeof(notes), 0 } };

static unsigned tune(unsigned n)
{
	const uint8_t *which = tunes[what ? ALARM(ALARM_SOUND) % OWN_SONG : 3];
	for (unsigned i = which[0];; i = i + 1 < which[2] ? i + 1 : which[0]) {
		unsigned length = ((notes[i] & 7u) + 1) * which[1];
		if (n < length)
			return n ? 0 : 56u + (notes[i] >> 3);
		n -= length;
	}
}

/* It begins softly and grows for half a minute. In headphones it is not louder than usual at first, and never loud, nor above
 * the volume limit. */
static uint32_t loudness(uint32_t t)
{
	static const uint8_t most[] = { 0xd8, 0xff, 0xb0, 0xff };
	uint32_t v = 0x70 + (t >> 8), top = most[ALARM(ALARM_LOUD)];
	if (!was_loud) {
		top = 0x40 + set.vol * 6;
		if (t > 30000 || top > 0xb0)
			top = in_limit(0xb0);
	}
	return v < top ? v : top;
}

/* Is it to be heard by everybody, or in headphones? */
static void find_way(void) { was_loud = bt_state != BT_CONNECTED && guard_settle() != JACK_PHONES; }

static SMALL void sing(void)
{
	chime_own = tune;
	chime_start(SND_OWN);
}

#endif
