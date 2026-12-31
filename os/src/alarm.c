/* See alarm.h. */
#include "alarm.h"
#include "ff.h"
#include "library.h"
#include "crash.h"
#include "lcd.h" /* clock_ms() */
#include "power.h"
#include "settings.h"
#include "ui.h"

#ifdef SIM
#define MORE
#else
#define MORE __attribute__((noinline, section(".more.alarm")))
#endif

struct ticking ticking EXTRA;
int alarm_seen EXTRA;

MORE int minute_of(uint32_t t) { return (int)((t >> 16 & 31) * 60 + (t >> 8 & 63)); }

MORE int clock_now(void)
{
	uint32_t d = REG(CLOCK_DATE); /* after an empty battery it may be anything, and tables are looked up by it */
	int there = DATE_YEAR(d) >= FIRST_YEAR && DATE_MONTH(d) - 1 < 12 && DATE_DAY(d);
	return there && (REG(CLOCK_CTL) & 16) ? minute_of(REG(CLOCK_TIME)) : -1;
}

/* for FatFs: date and time of what is written */
uint32_t disk_date EXTRA;
MORE DWORD get_fattime(void)
{
	uint32_t d = REG(CLOCK_DATE), t = REG(CLOCK_TIME);
	if (disk_date)
		return disk_date;
	if (clock_now() < 0)
		return (2025 - 1980) << 25 | 1 << 21 | 1 << 16;
	return (DATE_YEAR(d) + 20) << 25 | DATE_MONTH(d) << 21 | DATE_DAY(d) << 16 | (t >> 16 & 31) << 11 | (t >> 8 & 63) << 5;
}

/* Years that begin in March have their odd day at the end, and months whose lengths follow a line: 979 / 32 days each. */
MORE uint32_t clock_days(uint32_t date)
{
	uint32_t y = DATE_YEAR(date) + 100, m = DATE_MONTH(date);
	if (m < 3) {
		m += 12;
		y--;
	}
	return y * 1461 / 4 + (979 * m + 54) / 32 + DATE_DAY(date);
}

MORE void clock_str(char *b, int minute)
{
	time_str(b, (uint32_t)(set.clock & CLOCK_12H ? (minute + 660) % 720 + 60 : minute));
}

/* Until the second in which it comes is over: it would come again. A clock that stands still is not waited for. */
MORE void alarm_arm(void)
{
	int n = 0;
	ticking.state &= (uint8_t)~ALARM_CAME;
	do
		lasting(CLOCK_CTL, (REG(CLOCK_CTL) | 1) & (REG(CLOCK_BITS) | ~(uint32_t)ALARM_KNOWN));
	while (REG(CLOCK_TIME) == REG(CLOCK_ALARM) && clock_now() >= 0 && ++n < 1100);
	rtc_keep();
	lasting(PMU_WOKEN, WOKEN_ALARM); /* or a new start would take it for one by the alarm */
}

/* The clock has a sign of its own for an alarm that has come. That its time has passed is enough, too. */
MORE int alarm_look(void)
{
	int now = clock_now(), gone = now - alarm_seen, ago = now - minute_of(REG(CLOCK_ALARM));
	alarm_seen = now;
	if (ago < 0)
		ago += 1440;
	if (gone < 0)
		gone += 1440;
	int r = gone ? NEW_MINUTE : 0;
	if ((REG(CLOCK_CTL) & 1) || gone > ago)
		ticking.state |= ALARM_CAME;
	if (ticking.state & ALARM_CAME) {
		uint32_t days = ALARM(ALARM_DAYS), day = clock_days(REG(CLOCK_DATE)); /* the one it was meant for: */
		day -= now < ago + SNOOZED(REG(CLOCK_ALARM));
		uint32_t weekend = (day % 7 + 3) >> 3;
		if ((REG(CLOCK_CTL) & 2) && (days < WEEKDAYS || days == WEEKDAYS + weekend))
			return r | RING_ALARM;
		if (REG(CLOCK_TIME) != REG(CLOCK_ALARM)) /* or it takes a second */
			alarm_arm();
		r |= NOT_TODAY;
	}
	if ((ticking.state & TIMER_RUNS) && (int32_t)(clock_ms() - ticking.timer) >= 0)
		r |= RING_TIMER;
	return r;
}

AT_START int alarm_start(void)
{
	int by_alarm = LAST->how == RUNG || (REC->woken & WOKEN_ALARM) ? 2 : 0; /* power.c */
	if (!(REG(CLOCK_BITS) & ALARM_KNOWN)) /* one of the original system's */
		alarm_arm();
	alarm_seen = clock_now() - by_alarm; /* starting took a moment: no longer than two minutes */
	int r = alarm_look();
	if (by_alarm && (r & NOT_TODAY) && !(REC->woken & WOKEN_PLAY))
		power_off();
	if (by_alarm && (r & RINGS))
		ticking.state = ALARM_CAME | BY_ALARM;
	return r & RINGS;
}
