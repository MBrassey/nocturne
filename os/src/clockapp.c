/* Clock. Five pages, changed with Prev and Next: the time under the solid of the day, the next alarm, a stopwatch, a timer and a calendar. The alarms are a
 * program of their own (alarmsapp.c), which opens from the page of the next one, and so is what rings, also when the timer is over (ringapp.c). What is
 * always there of the clock, and its registers: alarm.c. See app.h. */
#include <stddef.h>
#include <string.h>
#include "app.h"
#include "alarm.h"
/* What sets the clock, and works out anew when each alarm rings next, is a file of its own (NOCCLOC0APP): the program is nearly as large as it may be.
 * set_code() reads it to where all pictures are made, so nothing of it may draw */
#ifdef SIM
#define SETS
#define SETS_CONST
#else
#define SETS       __attribute__((noinline, section(".clock_set")))
#define SETS_CONST __attribute__((section(".clock_set_const")))
#endif
#define TABLE_CODE SETS
#define TABLE_CONST SETS_CONST
#include "alarms.h"
#include "fed.h"
#include "style.h"
#include "figures.h"
#include "fs.h"
#include "keys.h"
#include "library.h"
#include "load.h"
#include "player.h"
#include "settings.h"
#define SOLID_KEPT 134 /* the edges and corners of the dodecahedron, and the orbit */
#include "solid.h"
#include "tapes.h"
#include "ui.h"
#include "names.h"

enum { CLOCK, ALARMS, WATCH, TIMER, DATES, PAGES };
enum { HOUR = 1, MIN, FORMAT, DAY, MONTH, YEAR, FIELDS }; /* what can be set. The day and the month begin with 0 */
#define TURN(ms) ((int)(ms) * 1118 >> 10) /* 60 seconds are one */

static int page, scrolled, changed;     /* changed: since the file was written */
static int field, value[FIELDS];      /* field: the one that is being set; 0 = none */
static uint32_t key_t, clock;         /* clock: clock_ms() at the last look. All that moves goes by that one moment */
static uint32_t date, seen;           /* the clock's date and time at the last look.. */
static int minute, second;            /* ..and what they say. The second in thousandths, so that it moves smoothly */
static int body;                      /* the solid of this day (solid.h) */
static int month, year;               /* the calendar shows; from 0 on */
static uint32_t shown;                /* of the stopwatch, or what is left of the timer; in ms */
static uint32_t zero;                 /* the clock is being set: when the minute that is chosen began; 0 = it waits for Play */

static uint8_t let_go = 1;            /* no button is down: one that is held changes the face once, not again and again */

/* ---------- what is there again after the player was off, or the battery empty ---------- */

#define LAPS 99
#define KEPT 0x314b4c43u /* "CLK1": another one when this changes. It is less than a sector, so in the file it is always whole */
static struct {
	uint32_t mark;
	uint16_t alarm, bits;   /* the only one that earlier versions had. By now alarmsapp.c has taken it over */
	struct ticking ticking; /* as if nothing ran; its state means nothing */
	uint32_t lap[LAPS];     /* in hundredths of a second */
} kept FAR;
_Static_assert(offsetof(__typeof__(kept), alarm) == KEPT_ALARM && offsetof(__typeof__(kept), bits) == KEPT_BITS, "alarmsapp.c reads them");

static void file(int save)
{
	static FIL f FAR;
	UINT n;
	if (own_open(&f, CLOCK_FILE, save ? FA_WRITE | FA_OPEN_ALWAYS : FA_READ) != FR_OK)
		return;
	FSIZE_t was = f_size(&f);
	f_unload(f.obj.fs); /* a new file is written in six places. The song would have to write what is left in memory when it reads on */
	feed_well();
	if (save)
		f_write(&f, &kept, sizeof(kept), &n);
	else
		f_read(&f, &kept, sizeof(kept), &n);
	f_unload(f.obj.fs);
	feed_well();
	f_done(&f, was);
}

/* so long it has run at that moment */
static uint32_t run(uint32_t now) { return ticking.state & WATCH_RUNS ? now - ticking.watch : ticking.watch; }

static void save(void)
{
	if (!changed)
		return;
	changed = 0;
	if (!playing) /* or the shell does it soon, with the place in the song */
		settings_save();
	kept.bits = 0;
	kept.mark = KEPT;
	kept.ticking = ticking;
	kept.ticking.watch = run(clock_ms());
	file(1);
}

static void recall(void)
{
	file(0);
	if (kept.mark != KEPT || kept.ticking.length > 7200 || kept.ticking.laps > LAPS) {
		memset(&kept, 0, sizeof(kept));
		kept.ticking.length = 300;
	}
	if (!ticking.length) { /* the first time since the player was switched on */
		kept.ticking.state = ticking.state;
		ticking = kept.ticking;
	}
	if (ticking.split != kept.ticking.split) /* there was no place to save them */
		ticking.laps = 0;
}

/* ---------- what moves ---------- */

/* The display in strips, and of each what the next picture has to draw: these columns and rows. Whatever moves says so while it is drawn */
#define STRIPS (LCD_H / STRIP_H)
static struct stale { int x0, x1, y0, y1; } stale[STRIPS] FAR;

static SMALL void moves(int x, int y, int w, int h)
{
	for (int i = y / STRIP_H, end = y + h; y < end; i++, y = i * STRIP_H) {
		struct stale *s = &stale[i];
		int to = end < (i + 1) * STRIP_H ? end : (i + 1) * STRIP_H;
		if (!s->x1)
			*s = (struct stale){ x, x + w, y, to };
		s->x0 = x < s->x0 ? x : s->x0;
		s->x1 = x + w > s->x1 ? x + w : s->x1;
		s->y0 = y < s->y0 ? y : s->y0;
		s->y1 = to > s->y1 ? to : s->y1;
	}
}

/* ---------- the sky ---------- */

/* The stars, and the orbit without what runs on it, change so slowly that they are drawn only ten times a second: as they were at that moment */
static int sky;       /* the first of its rows on this page, or 0 */
static uint32_t late; /* then it was; clock_ms() */

static void stars(void)
{
	sky = 20;
	for (uint32_t i = 1; i < 34; i++) {
		uint32_t s = i * 0x9e3779b1u, t = (late / 100 + (s >> 3)) & 63;
		t = t < 32 ? t : 63 - t;
		uint16_t *p = g_line(20 + (int)((s >> 8 & 1023) * 58 >> 10));
		if (p)
			mix(&p[s >> 25], T->text, 3 + (int)(t * (i % 4 ? 5 : 11) / 32));
	}
}

#define TILT 2700 /* so much from above, 15 degrees, one sees the orbit.. */
#define LEAN -1500 /* ..and it rises to the right */
#define SPIN (clock * 699 >> 8) /* one turn takes 24 seconds */

/* The solid of the day, its corners r from its middle, in 16ths of a pixel, and the orbit of the seconds round it: a star that begins behind it and is
 * back in a minute, which has come so many ms. Without that (below 0) it is faint, as something else stands in front of it */
static void orbit(int cy, int r, uint32_t spin, int ms)
{
	static int star[3];
	int far = (r * 17 >> 8) + 3; /* with its light */
	if (ms >= 0 && !sky)
		sky = cy - 20;
	if (!g_hit(cy - 38, 76))
		return;
	if (!solid_n) { /* else the strip before has had them */
		struct view v = { 64 * 16, cy * 16, r, TILT, LEAN, ms < 0 ? 5 : 16 };
		solid_in(body, (int)spin, &v);
		v.r = 57 * 16;
		if (ms >= 0) {
			solid_orbit(&v, TURN(ms + 50 - (int)(clock - late)), star); /* under the star, wherever it runs until the next time */
			solid_runs(&v, TURN(ms), star);
		}
	}
	solid_lines();
	moves(63 - far, cy - far, 2 * far + 2, 2 * far);
	if (ms < 0)
		return;
	moves((star[0] >> 4) - 8, (star[1] >> 4) - 8, 16, 16); /* where it is now, and a third of a second later */
	sign(POINT, star[0], star[1], 0, 21, T->text, 5);
}

/* A round glass, r pixels from its middle to its edge, with a liquid of light in it that is brightest at its surface: 256 = full. at: how far its waves are.
 * They are the same in all of a column */
static void glass(int cy, int r, int full, int at)
{
	int reach = r + 9, top = (r - 4) * 16 - (r * 2 - 14) * full / 16, wave[2];
	int from = g_y0 - cy > -reach ? g_y0 - cy : -reach, end = g_y1 - cy < reach ? g_y1 - cy : reach;
	if (from >= end)
		return;
	for (int x = g_x0 - 64 > -reach ? g_x0 - 64 : -reach; x < reach && 64 + x < g_x1; x++) {
		uint16_t *to = g_line(cy + from) + 64 + x;
		for (int i = 0; i < 2; i++)
			wave[i] = top - ((sine(x * 1300 + at + i * 26000) * 22 + sine(x * 2300 - at * 2) * 10) >> 14);
		for (int y = from; y < end; y++, to += LCD_W) {
			int u = x * 16 + 8, v = y * 16 + 8, d = root(u * u + v * v) - r * 16, in = -36 - d;
			if (d >= 0 && d < 144)
				*to = g_fine(*to, T->accent, (144 - d) * (144 - d) * full >> 15, x, y);
			for (int i = v - wave[0] < 16; i >= 0 && in > 0; i--) { /* another wave stands behind the first one, which covers it below its surface */
				int under = v - wave[i], k = i ? 64 : under < 16 ? under * 16 : 247 - under / 6;
				if (under > 0)
					*to = g_fine(*to, under < 36 ? g_mix(T->accent, T->text, 13 - under / 3) : T->accent, in < 16 ? k * in >> 4 : k, x, y);
			}
			d = __builtin_abs(d + 8);
			if (d < 16) /* the glass itself, with light from above on it */
				mix(to, g_mix(T->accent, T->text, v < 0 ? -v / 32 : 0), 16 - d);
		}
	}
}

/* ---------- the pages ---------- */

static SMALL int title(const char *s) { return ui_status(s, T->dim); }

/* of a page that says itself when the next alarm rings: the bell beside the battery would say that again, and take the room of the sleep timer or of the
 * sign of Bluetooth */
static SMALL int title_alarm(const char *s)
{
	uint8_t bell = alarm_near;
	alarm_near = 0;
	int room = title(s);
	alarm_near = bell;
	return room;
}

static SMALL void text(int x, int y, const char *s, uint16_t c, int before)
{
	FIT(&f_body, s, x == LCD_W / 2 ? LCD_W - 8 : LCD_W);
	g_text(&f_body, x - g_width(&f_body, s) * before / 2, y, s, c);
}

/* a time, with the day of the week in front if it is not before tomorrow at this time */
static void when(char *s, int wait)
{
	if (wait >= 1440) {
		put_word(s, MONDAY + (int)((clock_days(date) + (uint32_t)(minute + wait) / 1440) % 7), SHORT);
		s += strlen(s);
		*s++ = ' ';
	}
	clock_full(s, (minute + wait) % 1440);
}

static SMALL uint32_t seconds(void) { return (shown + 999) / 1000; } /* of the timer: the last one is over at 0 */

#define GAP "     " /* 15 pixels wide: the sign stands there */

/* Beside the battery what comes next, the timer that runs or the alarm, with its sign; or the day, if there is neither */
static SMALL int title_next(void)
{
	char s[sizeof GAP + TR_ROOM + sizeof GAP] = GAP, *words = s + sizeof GAP - 1;
	int wait = alarm_wait(), timer = (ticking.state & TIMER_RUNS) && (wait < 0 || (int)shown <= wait * 60000);
	if (!timer && wait < 0) {
		title(put_date(s, "L", date));
		return 0;
	}
	if (ui_says || !g_hit(0, HDR_H)) { /* what it says of headphones stands there now */
		title("");
		return 1;
	}
	if (timer)
		time_str(words, seconds());
	else
		when(words, wait);
	if (g_leftward(words)) /* the left end is where it ends */
		strcpy(words + strlen(words), GAP);
	else
		words = s;
	/* As it is all in one, the title line knows what has room beside it: the sleep timer, the sign of Bluetooth */
	if ((timer ? title : title_alarm)(words)) /* no message is there now */
		sign(SIGNS + (timer ? TIMER : ALARMS), 112, 60, 87, 11, T->accent, 0);
	return 1;
}

/* what two buttons do; the left one perhaps nothing at the moment */
static void buttons(int y, const struct icon *sign, const char *left, const struct icon *other, const char *right)
{
	if (!g_hit(y, 17))
		return;
	FIT_BOTH(&f_body, left ? left : "", right, LCD_W - 50);
	if (left)
		ui_button(3, y, sign, left);
	ui_button(-3, y, other, right);
}

static void tabs(void)
{
	for (int i = 0; i < PAGES && g_hit(143, 17); i++)
		sign(SIGNS + i, 112 + i * 416, 147 * 16, 87, 11, i == page ? T->accent : g_mix(T->bg2, T->dim, 11), i == page ? 3 : 0);
}

static int days_in(int m, int y) { return m == 1 ? 28 + !(y % 4) : 30 + (((m + 1) ^ (m + 1) >> 3) & 1); }

/* up and down of what is being set */
static void arrows(int x, int y0, int y1)
{
	ui_ways = 2;
	for (int i = 0; i < 4; i++) {
		g_rect(x - i, y0 + i, 2 * i + 1, 1, T->accent);
		g_rect(x - i, y1 - i, 2 * i + 1, 1, T->accent);
	}
}

static uint32_t chosen_day(void) { return DATE(value[YEAR] + FIRST_YEAR, value[MONTH] + 1, value[DAY] + 1); }
static int chosen_time(void) { return value[HOUR] * 60 + value[MIN]; }

static void hand(int at, int from, int to, int wide, uint16_t c)
{
	int n = to - from, y = down(from + n / 2, at) + 1312;
	struct line l = { 1024 + right(from, at), 1312 + down(from, at), 0, 0, right(n, at), down(n, at), 0, n };
	draw(&l, 1, (y - n / 2) >> 4, n >> 4, wide, c, 3);
	if (from < 0) /* its end: the rest of it is where the solid turns. The one of the minutes moves all the time, too */
		moves(((l.x + l.bx) >> 4) - 13, ((l.y + l.by) >> 4) - 13, 26, 26);
}

static void scene_hands(void)
{
	char s[8];
	title_next();
	orbit(82, 32 * 16, SPIN, -1);
	for (int i = 0; i < 12; i += 1 + (i == 2))
		hand(i * 65536 / 12, i % 3 ? 850 : 770, 865, i % 3 ? 13 : 22, i % 3 ? T->dim : T->text);
	hand(minute * 91, -80, 450, 34, T->text);
	hand(minute % 60 * 1092 + second / 55, -110, 704, 24, T->text);
	hand(TURN(second), -176, 770, 10, T->accent);
	hand(0, 0, 1, 42, T->accent);
	num_str(s, DATE_DAY(date)); /* in a window instead of the three, over the hands: so it can always be read */
	g_rrect(96, 74, 22, 17, 4, g_mix(T->bg2, T->accent, 5));
	text(107, 75, s, T->text, 1);
}

/* one of the values that can be set */
static void value_text(int x, int which, const char *s) { text(x, 127, s, field == which ? T->accent : T->dim, 1); }

static void scene_clock(void)
{
	char s[TR_ROOM];
	int at = field ? chosen_time() : minute, next = 0;
	if (field) {
		title(field < DAY ? "Set the time" : "Set the date");
	} else if (at < 0) {
		title("Clock");
	} else if (set.clock & CLOCK_HANDS) {
		scene_hands();
		return;
	} else {
		next = title_next();
	}
	stars();
	orbit(at < 0 ? 51 : 47, 23 * 16, SPIN, second);
	if (at < 0) {
		ui_center(94, &f_bold, "What time is it?", T->text);
		ui_button(0, 114, &k_play, "Set the clock");
	} else if (!field) {
		time_big(at, 100, 43, 0);
		text(64, 127, put_date(s, next ? "W, M D" : "M D", date), T->text, 1);
	} else {
		time_big(at, 100, 36, field);
		if (field < FORMAT)
			arrows(lit, 77, 124);
		if (field < DAY) {
			value_text(64, FORMAT, value[FORMAT] ? "12 hours" : "24 hours");
		} else {
			num_str(s, (uint32_t)value[DAY] + 1);
			value_text(17, DAY, s);
			put_word(s, JANUARY + value[MONTH], ALONE);
			MADE(s);
			value_text(60, MONTH, s);
			num_str(s, 2000 + FIRST_YEAR + (uint32_t)value[YEAR]);
			value_text(108, YEAR, s);
		}
		buttons(KEY_Y, &k_back, "Cancel", &k_play, field < DAY ? "Date" : "Done");
	}
}

/* The next one. All of them are in Alarms, and without the time none rings. */
static void scene_alarm(void)
{
	char s[TR_ROOM], t[TR_ROOM];
	const char *says = s;
	int wait = alarm_wait();
	if (wait < 0) {
		says = "Alarm";
	} else if (wait >= 1440) {
		put_word(t, MONDAY + (int)((clock_days(date) + (uint32_t)(minute + wait) / 1440) % 7), tape_on ? SHORT : ALONE);
		tr_put(s, "On _", t);
	} else if (wait >= 60) {
		tr_num(s, "In _ h _ min", (uint32_t)wait / 60);
		char *end = tr_num(s, s, (uint32_t)wait % 60);
		if (tape_on)
			no_last_word(s, end);
	} else {
		tr_num(s, "In _ min", (uint32_t)wait);
	}
	title_alarm(says);
	stars();
	sign(SIGNS + ALARMS, 40 * 16, 22 * 16, 384, 16, wait < 0 ? T->dim : T->text, wait < 0 ? 0 : 5);
	if (wait < 0)
		ui_center(94, &f_bold, minute < 0 ? "What time is it?" : "No alarm", T->text);
	else
		time_big((minute + wait) % 1440, 100, 43, 0);
	ui_button(0, 126, &k_play, minute < 0 ? "Set the clock" : "Alarms");
}

/* "0:17.89" */
static void exact(char *s, uint32_t n)
{
	time_str(s, n / 100);
	s += strlen(s);
	num_str(s, n % 100 + 100);
	*s = '.'; /* instead of the 1 */
}

static void scene_watch(void)
{
	char s[TR_ROOM];
	int laps = ticking.laps, best = 0, runs = ticking.state & WATCH_RUNS;
	title("Stopwatch");
	exact(s, shown / 10);
	moves((figures_in(s, 122, 43, 136, 0) >> 4) - 30, 37, 36, 30); /* the last two are never the same */
	for (int i = 0; i < laps; i++)
		best = kept.lap[i] < kept.lap[best] ? i : best;
	for (int i = laps - 1 - scrolled, y = 66; i >= 0 && y < 126; i--, y += 15) {
		int fastest = i == best && laps > 1;
		tr_num(s, "Lap _", (uint32_t)i + 1);
		text(10, y, s, fastest ? T->accent : T->dim, 0);
		exact(s, kept.lap[i]);
		text(118, y, s, fastest ? T->accent : T->text, 2);
	}
	if (!laps)
		orbit(94, 21 * 16, shown * 2099 >> 8, (int)(shown % 60000));
	buttons(126, &k_menu, runs ? "Lap" : shown ? "Reset" : 0, runs ? &k_pause : &k_play, runs ? "Stop" : shown ? "Go on" : "Start");
}

/* what is left, in ms */
static uint32_t rest(uint32_t now)
{
	uint32_t left = ticking.state & TIMER_STOPPED ? ticking.timer : ticking.length * 1000u;
	if (ticking.state & TIMER_RUNS)
		left = ticking.timer - now;
	return (int32_t)left < 0 ? 0 : left;
}

static void scene_timer(void)
{
	char s[TR_ROOM], t[TR_ROOM];
	const char *head = ticking.state & TIMER_RANG ? "Time's up" : "Timer";
	int runs = ticking.state & TIMER_RUNS, stopped = ticking.state & TIMER_STOPPED;
	if (runs && minute >= 0) {
		head = s;
		clock_str(t, (minute + (int)((uint32_t)second + shown) / 60000) % 1440); /* without "pm": it is two hours away at most, and the bell needs the room */
		tr_put(s, "Until _", t);
	}
	title(head);
	stars();
	uint32_t all = ticking.length * 1000u;
	glass(47, 26, (int)(shown < all ? shown * 256 / all : 256), -(int)(shown * 4474 >> 8)); /* a minute more or less leaves the waves where they are */
	if (runs)
		moves(37, 20, 54, 54); /* what is in it */
	time_str(s, seconds());
	figures_in(s, 122, 100, 172, 0);
	buttons(126, &k_menu, runs ? "+1 min" : stopped ? "Reset" : "Longer", runs ? &k_pause : &k_play, runs ? "Stop" : stopped ? "Go on" : "Start");
}

static void scene_dates(void)
{
	enum { WEEKS = 49, WEEK = 15 }; /* where the first one stands. The light on a day of the fifth ends above the signs of the buttons */
	char s[TR_ROOM];
	int from = WEEK_BEGINS;
	uint32_t day = DATE(year, month + 1, 1), days = clock_days(day);
	int at = (int)(days + 7 - (uint32_t)from) % 7, today = minute < 0 ? -1 : (int)(clock_days(date) - days), y = WEEKS;
	int all = days_in(month, year), here = (uint32_t)today < (uint32_t)all;
	put_date(s, "N Y", day); /* "September 2026" needs all of the width */
	g_text(&f_bold, (LCD_W - g_width(&f_bold, s)) / 2, 19, s, T->text);
	for (int i = 0; i < 7; i++) {
		put_initial(s, (i + from) % 7);
		FIT(&f_body, s, 17);
		text(10 + i * 18, 34, s, T->accent, 1);
	}
	if (here)
		ui_light(2 + (at + today) % 7 * 18, y + (at + today) / 7 * WEEK, 16, 16);
	for (int i = 0, x = 10 + at * 18; i < all; i++, at++, x += 18) {
		if (x > LCD_W) {
			x = 10;
			y += WEEK;
		}
		num_str(s, (uint32_t)i + 1);
		text(x, y, s, i == today ? T->sel_text : (at + from) % 7 > 4 ? T->dim : T->text, 1);
	}
	title("Calendar");
	if (y > WEEKS + 4 * WEEK) /* a month of six weeks */
		return;
	int away = minute >= 0 && !here;
	if (away)
		ui_button(22, 126, &k_vol, 0);
	buttons(126, &k_menu, away ? "" : "Earlier", away ? &k_play : &k_vol, away ? "Today" : "Later");
}

static void scene(void)
{
	static void (*const pages[])(void) = { scene_clock, scene_alarm, scene_watch, scene_timer, scene_dates };
	sky = 0;
	pages[page]();
	if (!field)
		tabs();
}

/* ---------- */

static void this_month(void)
{
	month = minute < 0 ? 0 : (int)DATE_MONTH(date) - 1;
	year = minute < 0 ? FIRST_YEAR + 1 : (int)DATE_YEAR(date);
}

/* ---------- setting ---------- */

/* the next of n with Down, the one before with M. With k + 1 it is the other way round, or Next and Prev */
static SMALL int step(int from, int k, int n) { return (from + (k & 1 ? n - 1 : 1)) % n; }

static void set_begin(void)
{
	int at = minute < 0 ? 720 : minute;
	page = CLOCK; /* the page of the alarm leads here, too */
	field = HOUR;
	value[HOUR] = at / 60;
	value[MIN] = at % 60;
	value[FORMAT] = set.clock & CLOCK_12H;
	value[DAY] = minute < 0 ? 0 : (int)DATE_DAY(date) - 1;
	this_month();
	value[MONTH] = month;
	value[YEAR] = year - FIRST_YEAR;
	zero = minute < 0 ? 0 : clock_ms() - (uint32_t)second;
}

static void look(void)
{
	static uint32_t since;
	uint32_t t = REG(CLOCK_TIME), ms;
	solid_n = 0; /* of the picture before */
	clock = clock_ms();
	if (clock - late > 90)
		late = clock;
	if (t != seen) /* seen up to a picture late: this one began when the one before was over, unless the two clocks have drifted apart */
		since = clock - since - 1000 < 40 ? since + 1000 : clock;
	seen = t;
	date = REG(CLOCK_DATE);
	minute = clock_now();
	ms = clock - since;
	second = (int)((t & 63) * 1000 + (ms < 1040 ? ms : 1040));
	body = field ? (int)(clock_days(chosen_day()) % 7) : minute < 0 ? TESSERACT : (int)(clock_days(date) % 7);
	shown = page == WATCH ? run(clock) : rest(clock);
	if (page != ALARMS && page != DATES)
		ticking.state |= BEDSIDE;
}

static SMALL int set_code(void) { return load("NOCCLOC0APP", strip, sizeof(strip)) != 0; }

SETS static void clock_set(void)
{
	uint32_t ctl = REG(CLOCK_CTL) & ~1u, t = (uint32_t)chosen_time() * 60 + (clock_ms() - zero) / 1000;
	if (t >= 86400) /* midnight has passed meanwhile: a second later the date is right, too */
		t = 86399;
	keep(CLOCK_CTL, ctl & ~16u);
	keep(CLOCK_TIME, t / 3600 << 16 | t / 60 % 60 << 8 | t % 60);
	keep(CLOCK_DATE, chosen_day());
	keep(CLOCK_CTL, ctl | CLOCK_RUNS);
	alarm_seen = clock_now();
	clock_moved();
}

static void set_key(int k)
{
	static const uint8_t most[] = { 0, 24, 60, 2, 31, 12, 100 - FIRST_YEAR };
	if (k == KEY_MENU || k == KEY_DOWN) {
		int n = field == DAY ? days_in(value[MONTH], value[YEAR] + FIRST_YEAR) : most[field];
		value[field] = step(value[field], k + 1, n);
		n = days_in(value[MONTH], value[YEAR] + FIRST_YEAR);
		if (value[DAY] >= n)
			value[DAY] = n - 1;
		if (field == MIN)
			zero = 0; /* the seconds begin when it is confirmed */
		set.clock = (uint8_t)((set.clock & ~CLOCK_12H) | value[FORMAT]);
	} else if (k == KEY_NEXT) {
		field = field == YEAR ? HOUR : field + 1;
	} else if (k == KEY_PREV) {
		field = field == HOUR ? YEAR : field - 1;
	} else if (k == KEY_BACK) {
		field = 0;
	} else if (k == KEY_PLAY) {
		if (!zero)
			zero = clock_ms();
		if (field < DAY) {
			field = DAY;
		} else if (set_code()) {
			clock_set();
			sim_strip("NOCCLOC0APP");
			field = 0;
		} else {
			app_say("Can't open: try again");
		}
	}
}

/* ---------- keys ---------- */

static void clock_key(int k)
{
	if (k == KEY_PLAY)
		set_begin();
	else if (minute >= 0 && let_go) {
		set.clock ^= CLOCK_HANDS;
		let_go = 0;
	}
}

static void watch_key(int k)
{
	uint32_t now = run(clock_ms()) / 10;
	if (k == KEY_PLAY) {
		ticking.watch = clock_ms() - ticking.watch; /* from when it began to how long it has run, and back */
		ticking.state ^= WATCH_RUNS;
	} else if (k == KEY_DOWN) {
		scrolled = scrolled + 4 < ticking.laps ? scrolled + 1 : 0;
	} else if (!(ticking.state & WATCH_RUNS)) {
		ticking.watch = ticking.split = ticking.laps = 0;
	} else if (ticking.laps < LAPS && !keys_again) {
		kept.lap[ticking.laps++] = now - ticking.split;
		ticking.split = now;
		scrolled = 0;
	}
}

static void timer_key(int k)
{
	static const uint8_t choice[] = { 1, 2, 4, 6, 8, 10, 12, 14, 16, 18, 20, 24, 30, 40, 50, 60, 80, 90, 100, 120, 150, 180, 240 };
	uint32_t n = 0, now = clock_ms(), minute = k == KEY_MENU ? 60000 : -60000u;
	if (k == KEY_PLAY) {
		if (!(ticking.state & (TIMER_RUNS | TIMER_STOPPED))) {
			ticking.timer = ticking.length * 1000u;
			ticking.state |= TIMER_STOPPED;
		}
		ticking.timer += ticking.state & TIMER_RUNS ? -now : now;
		ticking.state ^= TIMER_RUNS | TIMER_STOPPED;
	} else if (ticking.state & TIMER_RUNS) {
		if (rest(now) > 60000 || k == KEY_MENU)
			ticking.timer += minute;
	} else if (ticking.state & TIMER_STOPPED) {
		ticking.state ^= TIMER_STOPPED;
	} else {
		while (choice[n] * 30 < ticking.length) /* in half minutes */
			n++;
		ticking.length = (uint16_t)(choice[step((int)n, k + 1, sizeof(choice))] * 30);
	}
}

static void dates_key(int k)
{
	int m = step(year * 12 + month, k, 1200);
	if (k == KEY_PLAY) {
		this_month();
	} else {
		year = m / 12;
		month = m % 12;
	}
}

static int key(int k)
{
	static void (*const pages[])(int k) = { clock_key, clock_key, watch_key, timer_key, dates_key };
	int does = k == KEY_PLAY || k == KEY_MENU || k == KEY_DOWN;
	key_t = clock_ms();
	changed |= does;
	ticking.state &= (uint8_t)~(TIMER_RANG | BEDSIDE);
	if (field) {
		set_key(k);
	} else if (k == KEY_BACK) {
		return 0;
	} else if (k == KEY_NEXT || k == KEY_PREV) {
		page = step(page, k + 1, PAGES);
	} else if (page == ALARMS && minute >= 0) {
		if (k == KEY_PLAY) {
			app_next = NEXT_APPS(APP_ALARMS, APP_CLOCK);
			return 0;
		}
	} else if (does) {
		pages[page](k);
	}
	look();
	app_draw(0, LCD_H);
	if ((k == KEY_PLAY || (k == KEY_MENU && page == WATCH)) && !save_later()) /* or when the program ends */
		save();
	return 1;
}

static void part(void) /* of a strip; the title and what lies over it are the shell's */
{
	style_backdrop(0, PLAIN);
	scene();
}

/* A picture every 32 ms, or beside a song with each piece of it; and as many strips of it at a time as the song leaves time for */
static void tick(void)
{
	static int strip;
	uint32_t ms = app_time(), t0 = cycles(), was = shown;
	int m = minute, up = page == WATCH ? 0 : 999; /* seconds() */
	let_go |= !keys_down();
	if (strip == STRIPS) {
		if (clock_ms() - clock < (ms > 16 ? 32 : 20))
			return;
		if (page == WATCH && !(ticking.state & WATCH_RUNS))
			return;
		strip = 0;
		look();
		if (m != minute)
			moves(0, 0, LCD_W, LCD_H);
		if ((was + up) / 1000 != (shown + up) / 1000) /* a timer that runs stands in the title, also of the first page */
			moves(0, page == WATCH ? STRIP_H : 0, LCD_W, page == WATCH ? 46 : page == TIMER ? 129 : page == CLOCK);
		if (sky && late == clock)
			moves(0, sky, LCD_W, sky > 20 ? 40 : 58);
	}
	do {
		struct stale s = stale[strip];
		stale[strip].x1 = 0; /* what moves in it says so again */
		if (s.x1 && !strip)
			app_draw(0, STRIP_H);
		else if (s.x1)
			gfx_box(part, s.x0, s.y0, s.x1 - s.x0, s.y1 - s.y0);
		strip++;
	} while (strip < STRIPS && cycles() - t0 < ms * CYCLES_PER_MS);
}

static int open(void)
{
#ifndef SIM
	__attribute__((section(".stays"))) static const char part[] = "NOCCLOCWAPP"; /* link.ld: all other constants are that part */
	if (!load_by_strip(part, app_words, (uint32_t)__app_words_most))
		return 0;
#endif
	paper = on_paper();
	recall();
	if (ticking.state & (TIMER_RUNS | TIMER_RANG))
		page = TIMER;
	else if (ticking.state & WATCH_RUNS)
		page = WATCH;
	look();
	this_month();
	return 1;
}

static void close(void)
{
	ticking.state &= (uint8_t)~BEDSIDE;
	save();
}

APP_HEAD app_clock = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 0 };
