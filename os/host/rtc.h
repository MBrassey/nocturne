/* A model of the clock for tests (its registers: os/src/alarm.h). It runs by the time it is given, and is at least as strict as
 * the chip: a write that comes right after another one is lost; what is written counts, and outlives switching off, only after
 * the command that takes it over; the calendar runs only with both of its sources on, and is set only while it stands. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

enum { RTC_CTL, RTC_TAKE, RTC_ALARM, RTC_TIME, RTC_DATE, RTC_BITS, RTC_DAY, RTC_WD, RTC_FREE = 12, RTC_WORDS = 16 };
#define RTC_RUNS 0x20014u
static struct {
	volatile uint32_t shown[RTC_WORDS]; /* what a look finds */
	uint32_t given[RTC_WORDS];          /* that, when it was last looked at: a difference is a write past lasting() */
	uint32_t held[RTC_WORDS];           /* taken over */
	int64_t secs, looked;               /* since 2000: at `since`; and how far they have been compared with the alarm */
	uint64_t since, wrote, handed;      /* us */
	int came, setting, dated;
	const char *wrong;                  /* what no program may do */
} rtc;
static int rtc_signless, rtc_long; /* the alarm leaves no sign when it comes; the year has four digits */

static int rtc_running(void) { return (rtc.held[RTC_CTL] & RTC_RUNS) == RTC_RUNS; }
static int rtc_month(int y, int m) { return m == 2 ? 28 + !(y % 4) : 30 + ((m + (m > 7)) & 1); }
static int64_t rtc_count(uint64_t us) { return rtc.secs + (rtc_running() ? (int64_t)((us - rtc.since) / 1000000) : 0); }
static int rtc_in_day(uint32_t t) { return (int)(t >> 16 & 31) * 3600 + (int)(t >> 8 & 63) * 60 + (int)(t & 63); }

static int64_t rtc_read(uint32_t date, uint32_t time)
{
	int year = (int)(date >> 16 & 0xfff) % 100, month = (int)(date >> 8 & 15), d = (int)(date & 31) - 1;
	for (int y = 0; y < year; y++) d += 365 + !(y % 4);
	for (int m = 1; m < month; m++) d += rtc_month(year, m);
	return d * 86400ll + rtc_in_day(time);
}

static uint32_t rtc_date(int64_t secs)
{
	int d = (int)(secs / 86400) % 36525, y = 0, m = 1;
	for (; d >= 365 + !(y % 4); y++) d -= 365 + !(y % 4);
	for (; d >= rtc_month(y, m); m++) d -= rtc_month(y, m);
	return (uint32_t)((y + (rtc_long ? 2000 : 0)) << 16 | m << 8 | (d + 1));
}

static uint32_t rtc_time(int64_t secs)
{
	int s = (int)((secs % 86400 + 86400) % 86400); /* a clock that was never set stands before the year 2000 */
	return (uint32_t)(s / 3600 << 16 | s / 60 % 60 << 8 | s % 60);
}

/* the seconds until the alarm comes, from the one after `from` on; -1: never */
static int64_t rtc_next(int64_t from)
{
	if (!(rtc.held[RTC_CTL] & 2) || !rtc_running()) return -1;
	int64_t at = from + 1 + ((rtc_in_day(rtc.held[RTC_ALARM]) - (from + 1)) % 86400 + 86400) % 86400;
	for (int d = 0; rtc.held[RTC_DAY] && rtc_date(at) != rtc.held[RTC_DAY]; d++, at += 86400)
		if (d > 36525) return -1;
	return at - from;
}

static void rtc_step(uint64_t us)
{
	int64_t now = rtc_count(us), next;
	if (now > rtc.looked) {
		next = rtc_next(rtc.looked);
		if (next > 0 && rtc.looked + next <= now && !rtc_signless) rtc.came = 1;
		rtc.looked = now;
	}
	if (!rtc.dated || rtc.given[RTC_TIME] != rtc_time(now)) { /* a second is over */
		if (!(rtc.setting & 1)) rtc.shown[RTC_TIME] = rtc_time(now);
		if (!(rtc.setting & 2)) rtc.shown[RTC_DATE] = rtc_date(now);
		rtc.dated = 1;
	}
	rtc.shown[RTC_CTL] = (rtc.shown[RTC_CTL] & ~0x81u) | (uint32_t)rtc.came | (uint32_t)!((rtc_date(now) >> 16) % 4) << 7;
	for (int i = 0; i < RTC_WORDS; i++) rtc.given[i] = rtc.shown[i];
}

static void rtc_write(int i, uint32_t v, uint64_t us)
{
	rtc_step(us);
	if (us == rtc.wrote) return; /* lost */
	rtc.wrote = us;
	if (i == RTC_TAKE && v == 0xa596) {
		int64_t now = rtc_count(us);
		int ran = rtc_running(), other = 0;
		if (rtc.setting && ran) rtc.wrong = "the clock is set while it runs";
		if (rtc.setting && !ran) now = rtc_read(rtc.shown[RTC_DATE], rtc.shown[RTC_TIME]);
		for (int k = 0; k < RTC_WORDS; k++) {
			other |= k != RTC_TIME && k != RTC_DATE && rtc.held[k] != rtc.shown[k];
			rtc.held[k] = rtc.shown[k];
		}
		if (rtc.setting || !ran || !rtc_running()) {
			rtc.secs = now;
			rtc.since = us;
		}
		if (other || rtc.setting) rtc.looked = now - 1; /* this second counts, too */
		rtc.setting = 0;
		v = 0x5a69;
	}
	if (i == RTC_CTL && (v & 1)) rtc.came = 0;
	if (i == RTC_TIME || i == RTC_DATE) rtc.setting |= i == RTC_TIME ? 1 : 2;
	rtc.shown[i] = v;
	rtc.dated = 0;
	rtc_step(us);
}

/* For a look at a register. */
static volatile uint32_t *rtc_look(int i, uint64_t us)
{
	for (int k = 0; k < RTC_WORDS; k++)
		if (k != RTC_WD && rtc.shown[k] != rtc.given[k]) {
			uint32_t v = rtc.shown[k];
			rtc.shown[k] = rtc.given[k];
			rtc_write(k, v, rtc.handed);
			rtc.wrong = "a register of the clock was written without lasting()";
		}
	rtc_step(us);
	rtc.handed = us;
	return &rtc.shown[i];
}

/* "2026-12-31 23:59:50", and if it goes on, the alarm's time and CLOCK_BITS: " 06:59:02 5", or " 07:00 5". As if it had always been so. */
static void rtc_set(const char *s, uint64_t us)
{
	unsigned y, mo, d, h, mi, sec, ah, am, as = 0, bits = 0;
	int n = sscanf(s, "%u-%u-%u %u:%u:%u %u:%u:%u %u", &y, &mo, &d, &h, &mi, &sec, &ah, &am, &as, &bits);
	if (n < 6 || n == 7) { /* nobody would notice that an alarm is missing */
		fprintf(stderr, "not a time: %s\n", s);
		exit(2);
	}
	if (n == 8)
		sscanf(s, "%*s %*s %*s %u", &bits);
	rtc.shown[RTC_CTL] = (rtc.shown[RTC_CTL] & ~0x81u) | RTC_RUNS;
	if (n >= 8) {
		rtc.shown[RTC_CTL] |= 2;
		rtc.shown[RTC_ALARM] = ah << 16 | am << 8 | as;
		rtc.shown[RTC_BITS] = bits;
	}
	for (int k = 0; k < RTC_WORDS; k++) rtc.held[k] = rtc.shown[k];
	rtc.secs = rtc.looked = rtc_read(y % 100 << 16 | mo << 8 | d, h << 16 | mi << 8 | sec);
	rtc.since = us;
	rtc.dated = rtc.came = 0;
	rtc_step(us);
}

/* What holds while the player is off, as text, and from there. */
static void rtc_save(char *to, size_t n, int64_t secs, int came)
{
	snprintf(to, n, "%lld %d %x %x %x %x %x %x %x %x", (long long)secs, came, rtc.held[RTC_CTL] & ~0x81u, rtc.held[RTC_ALARM], rtc.held[RTC_BITS],
		rtc.held[RTC_DAY], rtc.held[12], rtc.held[13], rtc.held[14], rtc.held[15]);
}

static void rtc_restore(const char *s, uint64_t us)
{
	long long secs;
	sscanf(s, "%lld %d %x %x %x %x %x %x %x %x", &secs, &rtc.came, &rtc.held[RTC_CTL], &rtc.held[RTC_ALARM], &rtc.held[RTC_BITS],
		&rtc.held[RTC_DAY], &rtc.held[12], &rtc.held[13], &rtc.held[14], &rtc.held[15]);
	for (int k = 0; k < RTC_WORDS; k++) rtc.shown[k] = rtc.held[k];
	rtc.secs = rtc.looked = secs;
	rtc.since = us;
	rtc.wrote = us - 1;
	rtc.dated = 0;
	rtc_step(us);
}
