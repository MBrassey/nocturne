/* Clock. Five pages, changed with Prev and Next: the time under tonight's moon, the alarm, a stopwatch, a timer and a calendar.
 * When something rings, main.c opens this program whatever the player is doing, and goes on with that afterwards. What is always
 * there of it, and the registers of the clock: alarm.c. See app.h. */
#include <stddef.h>
#include <string.h>
#include "app.h"
#include "air.h"
#include "alarm.h"
#include "audio.h"
#include "bt.h"
#include "chime.h"
#include "fed.h"
#include "figures.h"
#include "fs.h"
#include "guard.h"
#include "keys.h"
#include "library.h"
#include "player.h"
#include "power.h"
#include "powermenu.h"
#include "radio.h"
#include "ringing.h"
#include "settings.h"
#include "ui.h"

enum { CLOCK, ALARMS, WATCH, TIMER, DATES, PAGES };
enum { HOUR = 1, MIN, FORMAT, DAY, MONTH, YEAR, FIELDS }; /* what can be set. The day and the month begin with 0 */
#define TURN(ms) ((int)(ms) * 1118 >> 10) /* 60 seconds are one */
enum { R_ON, R_DAYS, R_SOUND, R_LOUD, R_TIME, ROWS_ALARM };

static int page, row, scrolled;
static int field, value[FIELDS];      /* field: the one that is being set; 0 = none */
static uint32_t frame, key_t, clock;  /* clock: clock_ms() at the last tick */
static uint32_t date, seen;           /* the clock's date and time at the last look.. */
static int minute, second;            /* ..and what they say. The second in thousandths, so that it moves smoothly */
static int age;                       /* the moon's, 65536 from one new moon to the next */
static int month, year;               /* the calendar shows; from 0 on */
static uint32_t shown;                /* of the stopwatch, in hundredths of a second, or of the timer, in seconds */
static uint32_t zero;                 /* the clock is being set: when the minute that is chosen began; 0 = it waits for Play */

enum { RINGS_NOW = 1, LATER, ANSWERED };
static int ring;                      /* one of these; 0 = nothing rings, these are the pages */
static int nobody, over;              /* no button was pressed; the program ends */
static int was_locked, by_song;
static uint32_t ring_t, hold_t;       /* when that began; and since when Back or Play is held */
static uint8_t let_go = 1;            /* no button is down: one that is held changes the face once, not again and again */

/* ---------- what is there again after the player was off, or the battery empty ---------- */

#define LAPS 99
#define KEPT 0x314b4c43u /* "CLK1": another one when this changes. It is less than a sector, so in the file it is always whole */
#ifdef SIM
#define FAR
#else
#define FAR __attribute__((section(".bss.kept"))) /* behind the small variables: shorter code to reach those */
#endif
static struct {
	uint32_t mark;
	uint16_t alarm, bits;   /* the time that was chosen; CLOCK_BITS, and above them whether it is on */
	struct ticking ticking; /* as if nothing ran; its state means nothing */
	uint32_t lap[LAPS];     /* in hundredths of a second */
} kept FAR;
_Static_assert(offsetof(__typeof__(kept), bits) == KEPT_BITS, "usbapp.c changes them, too");

static void file(int save)
{
	static FIL f FAR;
	UINT n;
	const char *path = own_file(CLOCK_FILE);
	if (!path || f_open(&f, path, save ? FA_WRITE | FA_OPEN_ALWAYS : FA_READ) != FR_OK)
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

static int alarm_on(void) { return REG(CLOCK_CTL) & 2; }

static uint32_t run(void) { return ticking.state & WATCH_RUNS ? clock_ms() - ticking.watch : ticking.watch; }

static void save(void)
{
	if (!changed)
		return;
	changed = 0;
	if (!playing) /* or main.c does it soon, with the place in the song */
		settings_save();
	if (REG(CLOCK_BITS) & ALARM_KNOWN) { /* or what the file says still counts: look() */
		kept.alarm = (uint16_t)alarm_time();
		kept.bits = (uint16_t)(REG(CLOCK_BITS) | (uint32_t)alarm_on() << 8);
	}
	kept.mark = KEPT;
	kept.ticking = ticking;
	kept.ticking.watch = run();
	file(1);
}

static void load(void)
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

/* ---------- words ---------- */

enum { W_MONTHS = 4, W_DAYS = 16, W_MOON = 23, W_CHOICE = 31, W_GREET = 42 };
static const char words[] = "Alarm\0Days\0Sound\0Volume\0"
	"January\0February\0March\0April\0May\0June\0July\0August\0September\0October\0November\0December\0"
	"Monday\0Tuesday\0Wednesday\0Thursday\0Friday\0Saturday\0Sunday\0"
	"New moon\0Crescent\0Half moon\0Waxing moon\0Full moon\0Waning moon\0Half moon\0Crescent\0"
	"Once\0Every day\0Mon to Fri\0Weekend\0" "Nocturne\0Bells\0Beeps\0Last song\0" "Medium\0Loud\0Soft\0" /* fours, as in ALARM() */
	"Good night\0Good morning\0Good day\0Good evening";

static const char *word(int n)
{
	const char *s = words;
	while (n--)
		s += strlen(s) + 1;
	return s;
}

static char *put(char *to, const char *s)
{
	strcpy(to, s);
	return to + strlen(to);
}

static char *put_num(char *to, int n)
{
	num_str(to, (uint32_t)n);
	return to + strlen(to);
}

/* ---------- the sky ---------- */

static void stars(int h)
{
	for (uint32_t i = 1; i < 34; i++) {
		uint32_t s = i * 0x9e3779b1u, t = (frame + (s >> 3)) & 63;
		t = t < 32 ? t : 63 - t;
		uint16_t *p = g_line(20 + (int)((s >> 8 & 1023) * (uint32_t)h >> 10));
		if (p)
			mix(&p[s >> 25], T->text, 3 + (int)(t * (i % 4 ? 5 : 11) / 32));
	}
}

/* How far the moon is on its way from one new moon to the next, by the largest of its irregularities: right to a few hours. */
static int moon_age(uint32_t day, int at)
{
	uint32_t d = clock_days(day) - 36559, m = (uint32_t)at - 720; /* since noon on 1 January 2000 */
	uint32_t e = 3553491206u + d * 145441302u + m * 101001u;       /* a turn is all of 32 bits */
	int sun = (int)((4265488421u + d * 11758669u + m * 8166u) >> 16), a = (int)(e >> 16);
	int own = (int)((1610176038u + d * 155871437u + m * 108244u) >> 16);
	a += (1145 * sine(own) - 382 * sine(sun) + 232 * sine(2 * a - own) + 120 * sine(2 * a) + 39 * sine(2 * own)) >> 14;
	return a & 65535;
}

/* its dark seas, in 64ths of its radius */
static const int8_t seas[][3] = { { -17, -29, 25 }, { 14, -25, 16 }, { 27, -8, 19 }, { 48, -18, 10 }, { 42, 7, 14 },
	{ -40, -6, 25 }, { -33, 24, 12 }, { -13, 20, 18 } };

/* The moon as it looks at this age, in the middle of the screen, and its light, which reaches as far as `shine` pixels. */
static void moon(int cy, int r, int at, int shine)
{
	int s = sine(at), c = sine(at + 16384), light = (21000 - c) >> 10, reach = r + shine;
	uint16_t night = paper ? g_mix(T->bg, T->text, 11) : g_mix(T->bg2, T->surface, 13), day = paper ? T->bg : T->text;
	for (int y = -reach; y < reach; y++) {
		uint16_t *p = g_line(cy + y);
		for (int x = -reach; p && x < reach; x++) {
			int u = x * 16 + 8, v = y * 16 + 8, z = u * u + v * v, d = root(z) - r * 16, q = shine * 16 - (d < 0 ? 0 : d);
			uint16_t *to = &p[64 + x];
			if (d > -8 && q > 0)
				mix(to, T->accent, (q * q / (shine * shine) * light + ((x ^ y) & 1) * 512) >> 10);
			if (d >= 8)
				continue;
			z = r * r * 256 - z;
			z = (u * s - (z > 0 ? root(z) : 0) * c) / (r * 256) + 77; /* how high the sun stands there */
			z = z < 0 ? 0 : z > 256 ? 256 : z;
			for (unsigned i = 0; i < sizeof(seas) / 3; i++) {
				int e = u * 4 / r - seas[i][0], f = v * 4 / r - seas[i][1], g = seas[i][2] * seas[i][2], h = g - e * e - f * f;
				if (h > 0)
					z -= z * h / (2 * g);
			}
			mix(to, g_mix(night, day, z >> 4), d < -8 ? 16 : 8 - d);
		}
	}
}

/* The second hand: a star that goes round the moon once a minute, behind it above and before it below. */
static void orbit(int cy, int at, int front)
{
	for (int i = 200; i >= 0; i--) {
		int a = at - i * 328, x = right(57 * 16, a), y = cy * 16 + down(15 * 16, a) - x / 6;
		x += 64 * 16;
		if ((sine(a - 16384) > 0) != front)
			continue;
		for (int n = 0; n < 4; n++) { /* a point between the pixels */
			uint16_t *p = g_line((y >> 4) + (n >> 1));
			int u = n & 1 ? x & 15 : 16 - (x & 15), v = n & 2 ? y & 15 : 16 - (y & 15);
			if (p)
				mix(&p[(x >> 4) + (n & 1)], T->accent, (4 + (i < 50 ? 50 - i : 0) / 4) * u * v >> 8);
		}
		if (!i)
			sign(POINT, x + 8, y + 8, 0, 21, T->text, 5);
	}
}

/* ---------- the pages ---------- */

static SMALL void title(const char *s) { ui_status(s, T->dim); }

/* before: so many halves of it are left of x */
static SMALL void text(int x, int y, const char *s, uint16_t c, int before)
{
	g_text(&f_body, x - g_width(&f_body, s) * before / 2, y, s, c);
}

/* what two buttons do; the left one perhaps nothing at the moment */
static void buttons(int y, const struct icon *sign, const char *left, const struct icon *other, const char *right)
{
	if (!g_hit(y, 17))
		return;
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
	for (int i = 0; i < 4; i++) {
		g_rect(x - i, y0 + i, 2 * i + 1, 1, T->accent);
		g_rect(x - i, y1 - i, 2 * i + 1, 1, T->accent);
	}
}

static const char *day_word(uint32_t day) { return word(W_DAYS + (int)(clock_days(day) % 7)); }

/* "Tue 29 December", or beside the battery "Tue 29 Dec" */
static char *date_str(char *s, uint32_t day, int brief)
{
	put(s, day_word(day));
	s[3] = ' ';
	char *p = put_num(s + 4, (int)DATE_DAY(day));
	*p++ = ' ';
	put(p, word(W_MONTHS - 1 + (int)DATE_MONTH(day)));
	if (brief)
		p[3] = 0;
	return s;
}

static uint32_t chosen_day(void) { return DATE(value[YEAR] + FIRST_YEAR, value[MONTH] + 1, value[DAY] + 1); }
static int chosen_time(void) { return value[HOUR] * 60 + value[MIN]; }

static void hand(int at, int from, int to, int wide, uint16_t c)
{
	int n = to - from, x = right(from + n / 2, at) + 1024, y = down(from + n / 2, at) + 1312;
	struct line l = { 1024 + right(from, at), 1312 + down(from, at), 0, 0, right(n, at), down(n, at), 0, n };
	draw(&l, 1, (x - n / 2) >> 4, (y - n / 2) >> 4, n >> 4, n >> 4, wide, c, 3);
}

static void scene_hands(void)
{
	char s[32];
	title(date_str(s, date, 1));
	moon(109, 9, age, 5);
	for (int i = 0; i < 12; i++)
		hand(i * 65536 / 12, i % 3 ? 850 : 770, 865, i % 3 ? 13 : 22, i % 3 ? T->dim : T->text);
	hand(minute * 91, -80, 450, 34, T->text);
	hand(minute % 60 * 1092 + second / 55, -110, 704, 24, T->text);
	hand(TURN(second), -176, 770, 10, T->accent);
	hand(0, 0, 1, 42, T->accent);
}

/* "1:23:45"; of the seconds two figures */
static char *hms(char *p, uint32_t secs)
{
	if (secs >= 3600) {
		p = put_num(p, (int)(secs / 3600));
		*p++ = ':';
		if (secs % 3600 < 600)
			*p++ = '0';
	}
	time_str(p, secs % 3600);
	return p + strlen(p);
}

/* one of the values that can be set */
static void value_text(int x, int which, const char *s) { text(x, 127, s, field == which ? T->accent : T->dim, 1); }

static void scene_clock(void)
{
	char s[32];
	int at = minute, a = age, y = 47;
	const char *head = word(W_MOON + ((age + 4096) >> 13 & 7));
	if (field) {
		at = chosen_time();
		a = moon_age(chosen_day(), at);
		head = field < DAY ? "Set the time" : "Set the date";
	} else if (minute < 0) {
		a = 8000;
		y = 56;
		head = "Clock";
	} else if (set.clock & CLOCK_HANDS) {
		scene_hands();
		return;
	}
	title(head);
	stars(at < 0 ? 70 : 58);
	orbit(y, TURN(second), 0);
	moon(y, 20, a, 15);
	orbit(y, TURN(second), 1);
	if (at < 0) {
		ui_center(94, &f_bold, "What time is it?", T->text);
		ui_button(17, 114, &k_play, "Set the clock");
	} else if (!field) {
		time_big(at, 100, 43, 0);
		text(64, 127, date_str(s, date, 0), T->text, 1);
	} else {
		time_big(at, 100, 36, field);
		if (field < FORMAT)
			arrows(lit, 77, 124);
		if (field < DAY) {
			value_text(64, FORMAT, value[FORMAT] ? "am and pm" : "24 hours");
		} else {
			num_str(s, (uint32_t)value[DAY] + 1);
			value_text(17, DAY, s);
			value_text(60, MONTH, word(W_MONTHS + value[MONTH]));
			num_str(s, 2000 + FIRST_YEAR + (uint32_t)value[YEAR]);
			value_text(108, YEAR, s);
		}
		buttons(KEY_Y, &k_back, "Cancel", &k_play, field < DAY ? "Date" : "Done");
	}
}

/* the minutes until it rings */
static int until(void)
{
	uint32_t at = REG(CLOCK_ALARM), day = clock_days(date), days = at & 63 ? 0 : ALARM(ALARM_DAYS);
	int wait = minute_of(at) - minute;
	if (wait <= 0) {
		wait += 1440;
		day++;
	}
	for (; days >= WEEKDAYS && (day % 7 > 4) != (days == WEEKEND); day++)
		wait += 1440;
	return wait;
}

static void scene_alarm(void)
{
	char s[24];
	int on = alarm_on(), wait = until();
	put(s, "Alarm");
	if (ticking.state & ALARM_MISSED) {
		clock_str(put(s, "Missed at "), alarm_time());
	} else if (minute < 0) {
		put(s, "Set the clock");
	} else if (on && wait >= 1440) {
		put(put(s, "On "), word(W_DAYS + (int)(clock_days(date) + (uint32_t)(minute + wait) / 1440) % 7));
	} else if (on) {
		char *p = put(s, "In ");
		if (wait >= 60)
			p = put(put_num(p, wait / 60), " h ");
		put(put_num(p, wait % 60), " min");
	}
	if (row == R_TIME && !field)
		ui_light(3, 20, 122, 41);
	title(s);
	time_big(!field ? alarm_time() : chosen_time(), 41, 31, field ? field : row == R_TIME ? IN_LIGHT : on ? 0 : NONE_LIT);
	if (field) {
		arrows(lit, 19, 62);
		buttons(KEY_Y, &k_back, "Cancel", &k_play, "Done");
	}
	for (int i = 0; i < 4; i++) {
		int y = 63 + i * 20, sel = row == i && !field;
		if (sel)
			ui_mark(y);
		ui_row(y, 0, word(i), i ? word(W_CHOICE - 4 + 4 * i + (int)ALARM(2 * i)) : on ? "On" : "Off", sel);
	}
}

/* "0:17.89" */
static void exact(char *s, uint32_t n)
{
	s = hms(s, n / 100);
	num_str(s, n % 100 + 100);
	*s = '.'; /* instead of the 1 */
}

static void scene_watch(void)
{
	char s[24];
	int laps = ticking.laps, best = 0, runs = ticking.state & WATCH_RUNS;
	title("Stopwatch");
	exact(s, shown);
	figures_in(s, 122, 43, 136, 0);
	for (int i = 0; i < laps; i++)
		best = kept.lap[i] < kept.lap[best] ? i : best;
	for (int i = laps - 1 - scrolled, y = 66; i >= 0 && y < 126; i--, y += 15) {
		int fastest = i == best && laps > 1;
		put_num(put(s, "Lap "), i + 1);
		text(10, y, s, fastest ? T->accent : T->dim, 0);
		exact(s, kept.lap[i]);
		text(118, y, s, fastest ? T->accent : T->text, 2);
	}
	if (!laps) {
		orbit(96, TURN(shown % 6000 * 10), 0);
		orbit(96, TURN(shown % 6000 * 10), 1);
	}
	buttons(126, &k_menu, runs ? "Lap" : shown ? "Reset" : 0, runs ? &k_pause : &k_play, runs ? "Stop" : shown ? "Go on" : "Start");
}

/* what is left, in ms */
static uint32_t rest(void)
{
	uint32_t left = ticking.state & TIMER_STOPPED ? ticking.timer : ticking.length * 1000u;
	if (ticking.state & TIMER_RUNS)
		left = ticking.timer - clock_ms();
	return (int32_t)left < 0 ? 0 : left;
}

static void scene_timer(void)
{
	char s[24];
	int runs = ticking.state & TIMER_RUNS, stopped = ticking.state & TIMER_STOPPED;
	put(s, "Timer");
	if (runs && minute >= 0)
		clock_str(put(s, "Until "), (minute + (int)((uint32_t)second / 1000 + shown) / 60) % 1440);
	title(ticking.state & TIMER_RANG ? "Time's up" : s);
	stars(58);
	moon(47, 22, 65535 - (int)(shown < ticking.length ? shown * 32768 / ticking.length : 32768), 17);
	hms(s, shown);
	figures_in(s, 122, 100, 172, 0);
	buttons(126, &k_menu, runs ? "+1 min" : stopped ? "Reset" : "Longer", runs ? &k_pause : &k_play, runs ? "Stop" : stopped ? "Go on" : "Start");
}

static void scene_dates(void)
{
	char s[32], moons[20], *also = 0;
	int from = WEEK_BEGINS;
	uint32_t day = DATE(year, month + 1, 1), days = clock_days(day);
	int at = (int)(days + 7 - (uint32_t)from) % 7, today = minute < 0 ? -1 : (int)(clock_days(date) - days), y = 51;
	int all = days_in(month, year), here = (uint32_t)today < (uint32_t)all;
	put(moons, "Calendar");
	num_str(put(put(s, word(W_MONTHS + month)), " "), 2000 + (uint32_t)year);
	ui_center(20, &f_bold, s, T->text);
	for (int i = 0; i < 7; i++) {
		s[0] = word(W_DAYS + (i + from) % 7)[0];
		s[1] = 0;
		text(10 + i * 18, 36, s, T->accent, 1);
	}
	if (here)
		ui_light(2 + (at + today) % 7 * 18, y + (at + today) / 7 * 15, 16, 16);
	for (int i = 0, x = 10 + at * 18; i < all; i++, at++, x += 18, day++) {
		int a = moon_age(day, 0), b = moon_age(day, 1439), new = b < a, full = a < 32768 && b >= 32768, solid = paper ? new : full;
		int sign = (new || full) && i != today; /* a quiet one: only today lies in light */
		if (x > LCD_W) {
			x = 10;
			y += 15;
		}
		if (sign)
			g_rrect(x - 8, y, 16, 16, 8, g_mix(T->bg2, T->dim, solid ? 6 : 11));
		if (sign && !solid)
			g_rrect(x - 7, y + 1, 14, 14, 7, T->bg2);
		num_str(s, (uint32_t)i + 1);
		if (full) /* what the pale disc is; now and then a month has two */
			also = put(also ? put(also, ", ") : put(moons, "Full moon: "), s);
		text(x, y, s, i == today ? T->sel_text : (at + from) % 7 > 4 && !sign ? T->dim : T->text, 1);
	}
	title(moons);
	if (y >= 126) /* a month of six weeks */
		return;
	int away = minute >= 0 && !here;
	if (away)
		ui_button(22, 126, &k_vol, 0);
	buttons(126, &k_menu, away ? "" : "Earlier", away ? &k_play : &k_vol, away ? "Today" : "Later");
}

static void scene_ring(void)
{
	char s[32];
	int rings = ring == RINGS_NOW;
	title(what ? date_str(s, date, 1) : "Timer");
	stars(100);
	moon(61, 20, what ? age : 32768, 16 + (rings ? sine((int)frame * 5000) >> 12 : 0));
	ui_center(21, &f_bold, !what ? "Time's up" : ring == LATER ? "Rings again at" : word(W_GREET + ((minute + 60) / 360 & 3)), T->text);
	if (what)
		time_big(ring == LATER ? minute_of(REG(CLOCK_ALARM)) : minute, 106, 34, 0);
	else
		hms(s, ticking.length), figures_in(s, 122, 106, 136, 0);
	for (int i = 0; rings && i < (int)(clock - hold_t) * 11 >> 6; i++) { /* it grows while a button is held, in 170 parts */
		uint16_t *p = g_line(61 + (down(23 * 16, i * 386) >> 4));
		if (p)
			mix(&p[64 + (right(23 * 16, i * 386) >> 4)], T->text, 14);
	}
	const char *say = rings ? what ? "Any button: later" : "Press any button" : ring == LATER ? "Keep sleeping" : "The alarm is off";
	text(64, 127, say, T->text, 1);
	if (rings && what && g_hit(KEY_Y, 17)) {
		g_text(&f_body, 29, KEY_Y + 1, "Hold", T->text);
		ui_button(58, KEY_Y, &k_back, "Off");
	}
}

static void scene(void)
{
	static void (*const pages[])(void) = { scene_clock, scene_alarm, scene_watch, scene_timer, scene_dates };
	if (ring && !nobody) {
		scene_ring();
		return;
	}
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

static void set_begin(int alarm)
{
	int at = alarm ? alarm_time() : minute < 0 ? 720 : minute;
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
	if (t != seen)
		since = clock_ms();
	seen = t;
	date = REG(CLOCK_DATE);
	minute = clock_now();
	ms = clock_ms() - since;
	second = (int)((t & 63) * 1000 + (ms < 1000 ? ms : 999));
	age = moon_age(date, minute);
	shown = page == WATCH ? run() / 10 : (rest() + 999) / 1000;
	if (page != ALARMS && page != DATES)
		ticking.state |= BEDSIDE;
	if (minute >= 0 && !(REG(CLOCK_BITS) & ALARM_KNOWN) && (kept.bits & ALARM_KNOWN)) { /* the battery was empty */
		keep(CLOCK_BITS, kept.bits & 255);
		alarm_set(kept.alarm, 0, kept.bits >> 9 & 1);
	}
}

static void clock_set(void)
{
	uint32_t ctl = REG(CLOCK_CTL) & ~1u, t = (uint32_t)chosen_time() * 60 + (clock_ms() - zero) / 1000;
	if (t >= 86400) /* midnight has passed meanwhile: a second later the date is right, too */
		t = 86399;
	keep(CLOCK_CTL, ctl & ~16u);
	keep(CLOCK_TIME, t / 3600 << 16 | t / 60 % 60 << 8 | t % 60);
	keep(CLOCK_DATE, chosen_day());
	keep(CLOCK_CTL, ctl | CLOCK_RUNS);
	alarm_seen = clock_now();
}

static void set_key(int k)
{
	static const uint8_t most[] = { 0, 24, 60, 2, 31, 12, 100 - FIRST_YEAR };
	int last = page == ALARMS ? MIN : YEAR;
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
		field = field == last ? HOUR : field + 1;
	} else if (k == KEY_PREV) {
		field = field == HOUR ? last : field - 1;
	} else if (k == KEY_BACK) {
		field = 0;
	} else if (k == KEY_PLAY && page == ALARMS) {
		alarm_set(chosen_time(), 0, 1);
		field = 0;
		row = R_ON;
	} else if (k == KEY_PLAY) {
		if (!zero)
			zero = clock_ms();
		if (field < DAY) {
			field = DAY;
		} else {
			clock_set();
			field = 0;
		}
	}
}

/* ---------- ringing ---------- */

/* the chosen sound as loud as it will become, for some seconds: tick() */
static void sample(void)
{
	if (playing || radio_state != RADIO_OFF)
		return;
	find_way();
	what = 1;
	chime(1);
	sing();
	audio_volume(loudness(30000));
}

static void answer(int later)
{
	if (by_song)
		app_song(0);
	chime(1);
	ring = settled(minute, later, nobody) ? LATER : ANSWERED;
	ring_t = clock_ms() - (what ? 0 : 3000);
}

static void ring_begin(int r)
{
	what = r & RING_ALARM;
	ring = RINGS_NOW;
	ring_t = hold_t = clock = clock_ms();
	by_song = what && ALARM(ALARM_SOUND) == OWN_SONG && play_name[0] && !(ringing & THEN_SOUND) && !air_paused; /* it would end the radio */
	guard_loud = was_loud;
	guard_free = 1;
	nobody = what && (minute - minute_of(REG(CLOCK_ALARM)) + 1440) % 1440 > 10; /* the player was off, or busy */
	if (nobody)
		answer(0);
	else if (by_song)
		app_song(1);
}

static void ring_end(void)
{
	int r = alarm_look() & RINGS;
	if (r) {
		ring_begin(r);
		return;
	}
	guard_loud = guard_free = 0; /* first, or the speaker comes on again while the player switches itself off */
	if ((ticking.state & BY_ALARM) && (nobody || ring == LATER))
		power_sleep(1);
	keys_lock = was_locked;
	over = 1;
}

/* What was going on before goes on, unless it would now be heard where it was not. */
static void go_on(void)
{
	key_inject = KEY_NONE;
	if (ringing & THEN_RECORD) {
		key_inject = KEY_PLAY;
		return;
	}
	if ((ringing & THEN_SOUND) && (was_loud ? !nobody : bt_state == BT_CONNECTED || guard_jack() == JACK_PHONES))
		app_song(1);
	if (nobody)
		ringing = RINGING | (APP_CLOCK + 1); /* it opens again and tells it */
}

static void ring_tick(void)
{
	uint32_t t = clock - ring_t, v = REG(PMU_BASE + 0x64) & 0x3ff;
	if (over)
		key_inject = KEY_BACK;
	else if (ring != RINGS_NOW && t > 3000)
		ring_end();
	if (ring != RINGS_NOW)
		return;
	app_awake();
	if (!(REG(PMU_BASE + 0x2c) & 2) && (v < 512 || v >= 624)) /* neither Play nor Back is down */
		hold_t = clock;
	nobody = t > (ringing & THEN_RECORD ? 30000 : 180000);
	if (nobody || clock - hold_t > 1000) {
		answer(nobody && SNOOZED(REG(CLOCK_ALARM)) < 20);
		return;
	}
	if (!playing && chime_n < 0 && t > by_song * 2000u) /* or the song cannot be played, or has ended */
		sing();
	guard_loud |= t > 30000;
	audio_volume(loudness(t));
}

/* ---------- keys ---------- */

static void clock_key(int k)
{
	if (k == KEY_PLAY)
		set_begin(0);
	else if (minute >= 0 && let_go) {
		set.clock ^= CLOCK_HANDS;
		let_go = 0;
	}
}

static void alarm_key(int k)
{
	if (k == KEY_MENU || k == KEY_DOWN) {
		row = step(row, k, ROWS_ALARM);
	} else if (minute < 0) {
		page = CLOCK;
		set_begin(0);
	} else if (row == R_TIME) {
		set_begin(1);
	} else if (row == R_ON) {
		alarm_set(alarm_time(), 0, !alarm_on());
	} else {
		int at = 2 * row, n = row == R_LOUD ? 3 : 4;
		uint32_t bits = REG(CLOCK_BITS);
		keep(CLOCK_BITS, (bits & ~(3u << at)) | ((bits >> at & 3) + 1) % (uint32_t)n << at);
		if (row != R_DAYS && ALARM(ALARM_SOUND) != OWN_SONG)
			sample();
	}
}

static void watch_key(int k)
{
	uint32_t now = run() / 10;
	if (k == KEY_PLAY) {
		ticking.watch = clock_ms() - ticking.watch; /* from when it began to how long it has run, and back */
		ticking.state ^= WATCH_RUNS;
	} else if (k == KEY_DOWN) {
		scrolled = scrolled + 4 < ticking.laps ? scrolled + 1 : 0;
	} else if (!(ticking.state & WATCH_RUNS)) {
		ticking.watch = ticking.split = ticking.laps = 0;
	} else if (ticking.laps < LAPS) {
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
		if (rest() > 60000 || k == KEY_MENU)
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
	static void (*const pages[])(int k) = { clock_key, alarm_key, watch_key, timer_key, dates_key };
	int does = k == KEY_PLAY || k == KEY_MENU || k == KEY_DOWN;
	key_t = clock_ms();
	changed |= does;
	if (!ring)
		ticking.state &= (uint8_t)~(TIMER_RANG | ALARM_MISSED | BEDSIDE);
	if (ring) {
		if (!over && key_t - ring_t > 1500) { /* or it was meant for something else, or is only let go now */
			if (ring == RINGS_NOW)
				answer(1);
			else
				ring_end();
		}
		if (over) {
			go_on();
			return 0;
		}
	} else if (field) {
		set_key(k);
	} else if (k == KEY_BACK) {
		return 0;
	} else if (k == KEY_NEXT || k == KEY_PREV) {
		page = step(page, k + 1, PAGES);
	} else if (does) {
		pages[page](k);
	}
	look();
	app_draw(0, LCD_H);
	if ((k == KEY_PLAY || (k == KEY_MENU && page == WATCH)) && !save_later()) /* or when the program ends */
		save();
	return 1;
}

static void tick(void)
{
	static uint32_t t;
	uint32_t was = shown;
	int m = minute;
	clock = clock_ms();
	let_go |= !keys_down();
	if (ring)
		ring_tick();
	else if (chime_n > 90) /* four seconds of a sample */
		chime_n = CHIME_END;
	if (clock - t < (page == WATCH ? 50 : 100))
		return;
	t = clock;
	frame++;
	look();
	if (ring || m != minute)
		app_draw(0, LCD_H);
	else if (page == TIMER && was != shown)
		app_draw(0, 127);
	else if (page == CLOCK || page == TIMER)
		app_draw(HDR_H, page == CLOCK && (minute < 0 || (set.clock & CLOCK_HANDS)) ? 125 : 60);
	else if (page == WATCH && was != shown)
		app_draw(HDR_H, ticking.laps ? 47 : 108);
}

static int open(void)
{
	paper = (T->bg >> 5 & 63) > (T->text >> 5 & 63);
	load();
	if (ticking.state & ALARM_MISSED)
		page = ALARMS;
	else if (ticking.state & (TIMER_RUNS | TIMER_RANG))
		page = TIMER;
	else if (ticking.state & WATCH_RUNS)
		page = WATCH;
	look();
	this_month();
	if (ringing) {
		find_way();
		was_locked = keys_lock;
		keys_lock = 0;
		ring_begin(alarm_look());
	}
	return 1;
}

static void close(void)
{
	ticking.state &= (uint8_t)~(BEDSIDE | BY_ALARM);
	if (chime_n >= 0) /* its notes are here, and will be gone */
		chime_n = CHIME_END;
	save();
}

APP_HEAD app_clock = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 0 };
