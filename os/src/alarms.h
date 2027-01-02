/* The alarms: what is kept of them, and which one comes next. For Alarms (alarmsapp.c), for what rings (ringapp.c), and for whoever sets the clock.
 *
 * The clock's chip knows one time only. So the next alarm is worked out whenever something changes, and at every start, and stands in the registers of
 * the clock (alarm.h) with enough to ring by even if no file can be read. The file has all of them: a table that is shorter than a sector, so that it is
 * always the old one or the new one, and behind it the songs that were chosen, a sector each. A song that is new is written to a place that nothing leads
 * to yet, and then the table. docs/dev/clock.md has the rules. */
#ifndef A02_ALARMS_H
#define A02_ALARMS_H
#include <stddef.h>
#include <string.h>
#include "alarm.h"
#include "audio.h"
#include "keys.h"
#include "lang.h"
#include "fed.h"
#include "fs.h"
#include "library.h"
#include "lists.h"
#include "power.h"
#include "settings.h"

#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wunused-function" /* nobody needs all of this */
#ifndef TABLE_CODE /* where the code belongs, and its constants */
#define TABLE_CODE
#define TABLE_CONST
#endif
#ifdef SIM
#define FAR
#else
#define FAR __attribute__((section(".bss.far"))) /* a large variable lies behind the small ones: these are reached by shorter code then, 300 bytes in Alarms */
#endif

#define MOST 24         /* alarms */
#define NAPS_MOST 2     /* nobody comes: so often it comes again */
#define TABLE 0x314d4c41u /* "ALM1": another one when what follows changes */
#define NEVER 0xffffffffu
#define DAY_MIN 1440u   /* A moment is one number, in minutes: today() * DAY_MIN + the minute of the day */

enum { WAITS = 2, ALL_DAYS = 127 };
struct wake {
	uint16_t at;        /* the minute of the day */
	uint16_t day;       /* once: the day on which it rings; else one that is left out, or 0 */
	uint16_t secs;      /* its song begins there */
	uint8_t days;       /* bit 0 = Monday; none: once */
	uint8_t on;         /* or WAITS: then all days before that one are left out, too */
	uint8_t vol;        /* 1 to VOLMAX */
	uint8_t rise;       /* of `rises` */
	uint8_t rest;       /* minutes, until it comes again */
	uint8_t tune;       /* what sounds without a song, and if that cannot be played */
	uint8_t song;       /* its place in the file, from 1 on; 0 = none */
	uint8_t each;       /* another one of its folder every time: when it has rung, `song` is the next one there */
	uint8_t lost;       /* its song could not be played the last time */
	uint8_t later;      /* it was put off, until table.nap */
};
static struct table {
	uint32_t mark;      /* TABLE; 0 = this is not what the file has, and is not to be written there */
	uint32_t next;      /* the moment of the next one, as the registers have it; NEVER */
	uint32_t nap;       /* when the one that was put off comes again */
	uint32_t missed;    /* the last one that nobody has heard; 0 */
	uint8_t n;          /* so many there are */
	uint8_t naps;       /* so often in a row nobody was there */
	uint8_t open;       /* the number of the one that a song is being chosen for, + 1 */
	struct wake a[MOST];
	uint32_t sum;
} table FAR;
_Static_assert(sizeof(struct table) <= 512, "the table of the alarms has to be shorter than a sector");

TABLE_CONST static const uint8_t rises[] = { 0, 30, 60, 180 }; /* seconds */
TABLE_CONST static const struct wake usual = { .at = 7 * 60, .on = 1, .vol = 24, .rise = 1, .rest = 8 };
/* A file can have any number in it: of a later version, when somebody has gone back to this one, or of whoever has made it. Whatever it says, the alarm
 * rings, and nothing is looked up behind the end of a table. More ways to fade in and more tunes (TUNE() in tunes.h) are what a later version may well
 * have. Such a one is the usual one here, or the first, and its number stays in the file until somebody chooses another. In all the rest no version has
 * other numbers: in_range() sets them right. */
#define RISE_OF(w) ((w)->rise < sizeof(rises) ? (w)->rise : usual.rise)
#define RISE(w) rises[RISE_OF(w)]

/* ---------- the file ---------- */

/* The table, or what lies behind it: `at` is in sectors. 1 = done */
TABLE_CODE static int alarm_file(int save, uint32_t at, void *what, uint32_t bytes)
{
	static FIL f FAR;
	UINT n = 0;
	if (own_open(&f, ALARM_FILE, save ? FA_WRITE | FA_OPEN_ALWAYS : FA_READ) != FR_OK)
		return 0;
	FSIZE_t was = f_size(&f);
	f_unload(f.obj.fs); /* or a song would have to write what is left in memory when it reads on */
	feed_well();
	int ok = f_lseek(&f, at * 512) == FR_OK && f_tell(&f) == at * 512;
	ok = ok && (save ? f_write(&f, what, bytes, &n) : f_read(&f, what, bytes, &n)) == FR_OK && n == bytes;
	f_unload(f.obj.fs);
	feed_well();
	return (save ? f_done(&f, was) : f_close(&f)) == FR_OK && ok;
}

TABLE_CODE static uint32_t table_sum(void) { return sum_until(&table, offsetof(struct table, sum)); }

/* What no version writes: see RISE_OF() */
TABLE_CODE static void in_range(void)
{
	if (table.naps > NAPS_MOST)
		table.naps = 0;
	for (struct wake *a = table.a; a < table.a + table.n; a++) {
		a->at %= DAY_MIN;
		if (a->vol > VOLMAX)
			a->vol = usual.vol;
		if (!a->rest) /* or "later" would be never */
			a->rest = usual.rest;
		if (a->song > MOST + 1) /* free_place() in alarmsapp.c */
			a->song = 0;
	}
}

/* 0 = there is none, and it is empty now. After an error the next try starts the card anew (diskio.c) */
TABLE_CODE static int table_read(void)
{
	for (int tries = 0; tries < 2; tries++)
		if (alarm_file(0, 0, &table, sizeof(table)) && table.mark == TABLE && table.sum == table_sum() && table.n <= MOST) {
			in_range();
			return 1;
		}
	memset(&table, 0, sizeof(table));
	table.next = NEVER;
	return 0;
}

/* ---------- the next one ---------- */

/* A day, too, is a number, and two bytes have room for all of this century: whole weeks less than clock_days(), and whole rounds of the four bits in the
 * clock's registers. */
TABLE_CODE static __attribute__((noinline)) uint32_t today(void) { return clock_days(REG(CLOCK_DATE)) - 312 * 7 * 16; }
TABLE_CODE static __attribute__((noinline)) uint32_t moment(void) { return today() * DAY_MIN + (uint32_t)clock_now(); }

/* the last minute in which somebody has looked whether something is to ring: what comes behind it has not rung yet */
TABLE_CODE static uint32_t looked(void)
{
	return (today() - (alarm_seen > clock_now())) * DAY_MIN + (uint32_t)alarm_seen;
}

/* the first day on which it will be as late as this one says */
#define FIRST_DAY(w, after) ((after) / DAY_MIN + ((after) % DAY_MIN >= (w)->at))

/* the first moment after `after` at which it rings */
TABLE_CODE static uint32_t next_of(const struct wake *w, uint32_t after)
{
	uint32_t day = FIRST_DAY(w, after), days = w->days & ALL_DAYS ? w->days : ALL_DAYS; /* bit 7 alone: nobody knows when, so every day */
	if (!w->on || (!w->days && w->day < day))
		return NEVER;
	if (!w->days)
		day = w->day;
	else
		while (!(days >> day % 7 & 1) || day == w->day || (day < w->day && w->on == WAITS))
			day++;
	return day * DAY_MIN + w->at;
}

/* ..and also if it was put off. That counts only until it has come again, which may have been while the file was away */
TABLE_CODE static uint32_t rings_after(const struct wake *w, uint32_t after)
{
	uint32_t t = next_of(w, after);
	return w->later && table.nap > after && table.nap < t ? table.nap : t;
}

/* "once": the next time that it is so late */
TABLE_CODE static void once(struct wake *w, uint32_t after) { w->day = (uint16_t)(w->days ? 0 : FIRST_DAY(w, after)); }

static inline int loudness_of(uint32_t at, uint32_t bits) { return (int)((at & 3) | (bits >> 7 & 1) << 2) * 4 + 2; }

/* one of the clock's registers, which go on while the player is off */
TABLE_CODE static __attribute__((noinline)) void keep(uint32_t reg, uint32_t v)
{
	lasting(reg, v);
	rtc_keep();
}

/* The day on which somebody has set the clock, if the file has not heard of it; else 0 */
static uint16_t moved;

/* Four bits of the seconds in CLOCK_ALARM are two numbers: how often in a row nobody was there, and how often it was put off, where no file can say so.
 * As the first is never the larger one, it is a sign if it is: the file has not heard that the clock was set. Then it is 3 less the days that are between
 * that and this alarm, and the second number says how often nobody was there. */
static inline uint32_t said(int second) { return REG(CLOCK_ALARM) >> (second ? 4 : 2) & 3; }
TABLE_CODE static uint32_t unheard(uint32_t when)
{
	uint32_t days = when / DAY_MIN - moved, nobody = when == table.nap ? table.naps : 0, most = 2 - nobody;
	if (!moved || days > (table.mark ? 1 : 2)) /* every one for a single day has rung, if this is the next one of all that the file has */
		return 0;
	return (3 - (days < most ? days : most)) << 2 | nobody << 4; /* there is no room for more days: one may ring once too often then */
}

/* `when` is the next one. The registers have the minute before: a dark display uses it to become light. */
TABLE_CODE static void alarm_is(uint32_t when, uint32_t vol, int again)
{
	uint32_t ctl = REG(CLOCK_CTL) & ~3u, on = when != NEVER, lead = when - 1, loud = (vol + 1) / 4;
	uint32_t at = on ? lead % DAY_MIN / 60 << 16 | lead % DAY_MIN % 60 << 8 | unheard(when) | (loud & 3) : REG(CLOCK_ALARM);
	uint32_t bits = ALARM_LAID | ALARM_KNOWN | (lead / DAY_MIN & 15) << ALARM_DAY | (again ? ALARM_AGAIN : 0) | loud >> 2 << 7;
	int anew = (REG(CLOCK_CTL) & 2) != on << 1 || REG(CLOCK_ALARM) != at;
	if (anew || ((REG(CLOCK_BITS) ^ bits) & 255)) {
		if (anew) { /* the clock stands still for that, and loses up to a second. For the next day alone it does not */
			keep(CLOCK_CTL, ctl & ~16u);
			keep(CLOCK_ALARM, at);
			keep(CLOCK_DAY, 0);
		}
		keep(CLOCK_BITS, bits);
		keep(CLOCK_CTL, ctl | 1 | on << 1);
	}
	alarm_arm();
	if (on && moment() >= lead) /* that minute has begun: the chip will not tell */
		ticking.state |= ALARM_CAME;
}

/* works it out anew: what comes after this moment. What has been is over: that one was put off, and the single day of one */
TABLE_CODE static void alarms_after(uint32_t base)
{
	const struct wake *best = &usual;
	if (clock_now() < 0)
		return;
	table.next = NEVER;
	for (struct wake *a = table.a; a < table.a + table.n; a++) {
		uint32_t t = rings_after(a, base);
		if (table.nap <= base)
			a->later = 0;
		if (t == NEVER)
			a->on = 0;
		if (t < table.next) {
			table.next = t;
			best = a;
		}
	}
	alarm_is(table.next, best->vol, best->days);
}
TABLE_CODE static void alarms_next(void) { alarms_after(looked()); }

/* When the one in the clock's registers rings, or has: they are written before the file, so if that could not be saved they know better. was: what the
 * file says. The registers have four bits of the day; what is not within a week has been */
TABLE_CODE static uint32_t registered(uint32_t was)
{
	uint32_t bits = REG(CLOCK_BITS), at = (uint32_t)minute_of(REG(CLOCK_ALARM)), day = today(), ahead = ((bits >> ALARM_DAY) - day) & 15;
	if (!(bits & ALARM_KNOWN) || !(bits & ALARM_LAID)) /* the battery was empty, or an earlier version has written them */
		return was;
	if (!(REG(CLOCK_CTL) & 2))
		return NEVER;
	if (was != NEVER && (was - 1) % DAY_MIN == at && !(((was - 1) / DAY_MIN ^ bits >> ALARM_DAY) & 15))
		return was;
	return (day + ahead - (ahead > 8 ? 16 : 0)) * DAY_MIN + at + 1;
}

/* The days as they are since the clock was set on this day: one for a single day is for the next time that it is so late, unless that has been, and a day
 * that is left out stays that only if it is one of the next */
TABLE_CODE static void renew(uint32_t set_on, uint32_t after)
{
	for (struct wake *a = table.a; a < table.a + table.n; a++) {
		if (!a->days || a->day - set_on > 7)
			once(a, after);
		if (!a->days && a->day > set_on + 1)
			a->on = 0;
	}
}

/* The file, as it is today: table_read(), and if it has not heard that the clock was set, with other days */
TABLE_CODE static int table_now(void)
{
	uint32_t when = registered(NEVER);
	moved = (uint16_t)(when != NEVER && said(0) > said(1) ? when / DAY_MIN - (3 - said(0)) : 0);
	if (!table_read())
		return 0;
	if (moved) {
		uint32_t from = looked();
		renew(moved, when > from ? from : when - 1);
		table.next = when;
	}
	return 1;
}

/* 1 = done. Only if it is not, and the clock was set, the registers need the sign for that */
TABLE_CODE static int table_save(void)
{
	uint32_t at = REG(CLOCK_ALARM), bits = REG(CLOCK_BITS);
	table.sum = table_sum();
	int saved = table.mark && alarm_file(1, 0, &table, sizeof(table));
	if (moved) {
		moved = saved ? 0 : moved;
		alarm_is(registered(table.next), (uint32_t)loudness_of(at, bits), bits & ALARM_AGAIN);
	}
	return saved;
}

/* Is that one in the file, with its days? Of these the registers know nothing: when they had to say by themselves what comes next, that was every day, at
 * the time at which it has rung last */
TABLE_CODE static int known(uint32_t when)
{
	for (const struct wake *a = table.a; a < table.a + table.n; a++)
		if (a->on && a->days && !((when - (a->later ? table.nap : a->at)) % DAY_MIN))
			return 1;
	return 0;
}

/* What the file says is what rings next, after this moment: a computer may have put it there. But if it is older than the registers, these know better,
 * as of one that was put off */
TABLE_CODE static void agree(uint32_t from)
{
	uint32_t was = registered(table.next), at = REG(CLOCK_ALARM), bits = REG(CLOCK_BITS);
	int knows = (bits & ALARM_AGAIN) && was > from + 60 && known(was);
	alarms_after(from);
	if (was > from && was < table.next && !knows)
		alarm_is(was, (uint32_t)loudness_of(at, bits), bits & ALARM_AGAIN);
}

/* Without a file there is only the one that the registers know: this is the moment at which it rings. It stays on its day, and one that repeats is there every
 * day after that. */
TABLE_CODE static struct wake *only(uint32_t due)
{
	uint32_t bits = REG(CLOCK_BITS);
	struct wake *w = table.a;
	memset(&table, 0, sizeof(table));
	table.n = 1;
	table.next = due;
	*w = usual;
	w->at = (uint16_t)(due % DAY_MIN);
	if (bits & ALARM_LAID)
		w->vol = (uint8_t)loudness_of(REG(CLOCK_ALARM), bits);
	if (bits & ALARM_AGAIN)
		w->days = ALL_DAYS;
	if (!w->days)
		w->day = (uint16_t)(due / DAY_MIN);
	else if (next_of(w, looked()) < due)
		w->day = (uint16_t)(due / DAY_MIN - 1), w->on = WAITS;
	return w;
}

/* What rings now, or in a minute. Where the file says something else than the registers, or cannot be read, these count. */
TABLE_CODE static struct wake *what_rings(void)
{
	uint32_t lead = REG(CLOCK_BITS) & ALARM_LAID, is = moment(), due = is / DAY_MIN * DAY_MIN + (uint32_t)minute_of(REG(CLOCK_ALARM)) + lead;
	struct wake *w = table.a;
	due -= due > is + lead ? DAY_MIN : 0;
	table.next = due;
	for (; w < table.a + table.n; w++)
		if (rings_after(w, due - 1) == due)
			return w;
	return only(due);
}

/* ---------- an answer ---------- */

enum {
	EARLY_MS = 1500,     /* a button before that was meant for something else */
	HOLD_MS = 1000,      /* Play or Back for so long is for off. Any other press is for later */
	LONGEST_MS = 180000  /* so long nobody comes, while it is as loud as it gets: then it rests, and comes again (NAPS_MOST) */
};

/* Play or Back is down */
static int held(void) { return (REG(PMU_BASE + 0x2c) & 2) || ladder_key() == KEY_BACK; }

/* This moment, or the next one if that is nearer: it has no seconds, and "in eight minutes" is not to be seven and a bit */
static inline uint32_t nearest(uint32_t is) { return is + ((REG(CLOCK_TIME) & 63) >= 30); }

/* the last moment up to this one at which it was so late */
static inline uint32_t last_of(const struct wake *w, uint32_t is) { return (is / DAY_MIN - (is % DAY_MIN < w->at)) * DAY_MIN + w->at; }

/* It has rung. rest: somebody wants to sleep on for so many minutes, or nobody was there, and then it comes again. 0 = it is over, and so is every
 * other one whose time has come, or that was put off. */
TABLE_CODE static void settle(struct wake *w, uint32_t rest, int nobody)
{
	uint32_t is = moment();
	table.nap = nearest(is) + rest;
	table.naps = (uint8_t)(rest && nobody ? table.naps + 1 : 0);
	if (nobody && !rest) {
		table.missed = last_of(w, is);
		ticking.state |= ALARM_MISSED;
	}
	for (struct wake *a = table.a; a < table.a + table.n; a++)
		a->later = rest && a == w;
	alarms_next();
}

/* Somebody has set the clock, or the date. None rings for that, and none was missed: renew(). One that was put off waits as long once more. */
TABLE_CODE static void clock_moved(void)
{
	if (clock_now() < 0)
		return;
	alarm_seen = clock_now();
	if (!table_read()) {
		if (!(REG(CLOCK_CTL) & 2))
			return;
		only(today() * DAY_MIN + (uint32_t)minute_of(REG(CLOCK_ALARM)) + 1);
	}
	uint32_t is = moment();
	renew(today(), is);
	for (struct wake *a = table.a; a < table.a + table.n; a++) {
		if (!(REG(CLOCK_BITS) & ALARM_LAID)) /* the battery was empty: that is long ago */
			a->later = 0;
		if (a->later)
			table.nap = is + a->rest;
	}
	alarms_next();
	moved = (uint16_t)today();
	table_save();
}

#pragma GCC diagnostic pop
#endif
