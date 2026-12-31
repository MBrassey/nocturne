/* Steps. Five pages, changed with Prev and Next: a day with its goal, a week, a month, a walk of its own, and what can be chosen. What
 * is always there of it, and counts: steps.c. See app.h. */
#include <string.h>
#include "app.h"
#include "alarm.h"
#include "keys.h"
#include "library.h"
#include "player.h"
#include "powermenu.h"
#include "radio.h"
#include "sd.h"
#include "settings.h"
#include "steps.h"
#include "wires.h"
#include "ui.h"
#define NEON_PEN { 16, 16, 48, 32, 13 }, { 16, 16, 16, 16, 0 }, /* the pages: a ring.. */ \
	{ 6, 29, 6, 19, 0 }, { 16, 29, 16, 5, 0 }, { 26, 29, 26, 12, 0 }, /* ..days.. */ \
	{ 5, 6, 5, 6, 0 }, { 16, 6, 16, 6, 0 }, { 27, 6, 27, 6, 0 }, { 5, 17, 5, 17, 0 }, { 16, 17, 16, 17, 0 }, { 27, 17, 27, 17, 0 }, \
	{ 5, 28, 5, 28, 0 }, { 16, 28, 16, 28, 0 }, { 27, 28, 27, 28, 0 }, /* ..more of them.. */ \
	{ 16, 11, 26, 6, 9 }, { 9, 17, 16, 31, 0 }, { 23, 17, 16, 31, 0 }, { 16, 11, 16, 11, 0 }, /* ..a place on a map.. */ \
	{ 3, 9, 29, 9, 0 }, { 3, 23, 29, 23, 0 }, { 10, 6, 10, 12, 0 }, { 21, 20, 21, 26, 0 } /* ..and what can be moved */
#define NEON_FIRST PENS, PENS + 2, PENS + 5, PENS + 14, PENS + 18, PENS + 22
#include "neon.h"

enum { DAY, WEEK, MONTH, WALK, CHOICES, PAGES, RECORD };
enum { COUNTING, GOAL, HEIGHT, WEIGHT, UNITS, ROWS_ALL };
/* steps.wish.bits. A walk goes on, or is held, or is over and still to be seen. */
enum { OFF = 1, MILES = 2, WALK_RUNS = 4, WALK_HELD = 8, WALK_OVER = 16, WALK_BITS = 28 };
#define MARK 0x53 /* another one when struct wish changes */
#define DAYS 416  /* no day has a place from here on */

struct sum { uint32_t date, steps, time; }; /* as in struct day */
static struct sum year[DAYS]; /* the last twelve months, as the file has them */
static struct sum now, walk;  /* today, and the walk: what is on show. Counting goes on even while a picture is drawn */
static uint32_t secs;         /* since the walk began, without the pauses */
static int page, row, edit;   /* edit: the row's value is being changed */
static int back;              /* the day on show: so many before today */
static uint32_t keeps;        /* the storage that these days are from; 0 = there is no place for the file */
static uint32_t newest;       /* the wish.news in it */
static int opened;
static FIL file;
static uint32_t since;        /* when the page was opened.. */
static int grown;             /* ..because its picture grows out of nothing: 1024 = all is there */

/* ---------- the file ---------- */

enum { GOAL_LEAST = 1000, GOAL_MOST = 40000, CM_LEAST = 80, CM_MOST = 220, KG_LEAST = 15, KG_MOST = 200, DAY_MOST = 200000 };

static void seal(void)
{
	steps.today.sum = steps_sum(&steps.today);
	steps.wish.sum = steps_sum(&steps.wish);
}

/* Is it one, and has it been chosen here? */
static int usable(const struct wish *w)
{
	return w->mark == MARK && w->sum == steps_sum(w) && w->goal >= GOAL_LEAST << 8 && w->goal <= GOAL_MOST << 8
		&& w->height >= CM_LEAST && w->height <= CM_MOST && w->weight >= KG_LEAST && w->weight <= KG_MOST;
}

/* Everything that a file knows. If memory knows nothing since the player was off, it goes on where that was. */
static void load_from(const char *path)
{
	static union { struct day day; struct wish wish; } part[32];
	int fresh = steps.wish.news < 2, forgotten = !steps.today.date && !steps.today.steps, whole = 0;
	uint32_t today = clock_now() < 0 ? 0 : REG(CLOCK_DATE);
	UINT n;
	if (f_open(&file, path, FA_READ) != FR_OK)
		return;
	for (uint32_t i = 0; i < 2 * PLACES; i++) {
		struct day *d = &part[i % 32].day;
		struct wish *w = &part[i % 32].wish;
		uint32_t at = i % PLACES;
		if (!(i % 32)) {
			player_fill();
			memset(part, 0, sizeof(part));
			if (f_read(&file, part, sizeof(part), &n) != FR_OK || !n)
				break;
		}
		if (at == WISHES && w->news > newest && usable(w)) {
			newest = w->news;
			if (fresh)
				steps.wish = *w;
		}
		if (at >= DAYS || at != STEPS_AT(d->date) || d->sum != steps_sum(d) || d->steps > DAY_MOST << 8)
			continue;
		if (d->date > year[at].date || (d->date == year[at].date && d->steps > year[at].steps)) /* not last year's */
			year[at] = (struct sum){ d->date, d->steps, d->time };
		if (forgotten && d->date <= today && (d->date > steps.today.date || (d->date == steps.today.date && d->steps >= steps.today.steps))) {
			steps.today = *d;
			pace.kept = d->steps; /* these need not be added once more */
			pace.kept_time = d->time;
			whole = 1;
		}
	}
	f_close(&file);
	if (fresh && !whole) /* a walk that went on there, but its steps are not known here: it is over */
		steps.wish.bits &= (uint8_t)~WALK_RUNS;
	seal();
}

/* What was chosen, and the walk. Without a place for the file it lasts until the player is switched off. */
static void save(void)
{
	UINT n;
	steps.wish.news++;
	seal();
	if (steps_open(&file)) {
		f_lseek(&file, WISHES * sizeof(steps.wish) + steps.wish.news % 2 * STEPS_HALF);
		f_write(&file, &steps.wish, sizeof(steps.wish), &n);
		player_fill();
		f_close(&file);
	}
	steps_day();
}

static void sensor(void);

/* Where the file is now. Every card has a number of its own: it may be exchanged while something else is to be seen. */
static uint32_t place(void) { return !own_file(STEPS_FILE) ? 0 : HAS(CARD) ? sd_id | 2 : 1; }

/* The one in the player, and the one on the card, if these are two: days that were counted before the player had one count, too. */
static void load(void)
{
	keeps = place();
	const char *path = own_file(STEPS_FILE);
	newest = 0;
	memset(year, 0, sizeof(year));
	if (path)
		load_from(path);
	if (path && path[0] == '1' && HAS(CARD))
		load_from(STEPS_FILE);
	if (path && steps.wish.news > 1 && steps.wish.news != newest) { /* another card, or a new one: what was chosen last counts */
		if (steps.wish.news < newest)
			steps.wish.news = newest;
		save();
	}
	if (pace.there == AWAKE && steps.wish.bits & OFF) /* that says the file */
		sensor();
	if (opened && path && pace.there) {
		if (steps_open(&file))
			f_close(&file);
		else
			app_say(no_save(path));
	}
}

/* ---------- the sensor ---------- */

#define ID 0x13

/* Awake or asleep, as it is wanted. pace.there says what came of it. */
static void sensor(void)
{
	static const uint8_t set[][2] = { { 0x0f, 0x42 }, { 0x10, 0x06 }, { 0x11, 0x1c }, { 0x11, 0x9e } }; /* 8 g, 62.5 times a second; on; off */
	uint8_t id = 0;
	int off = steps.wish.bits & OFF;
	for (int i = 0; i < 3 && id != ID; i++)
		wires(SENSOR, (const uint8_t *)"\1", 1, &id, 1);
	for (int i = off ? 3 : 0; i < 3 + off && id == ID; i++)
		wires(SENSOR, set[i], 2, 0, 0);
	if (pace.there != AWAKE) /* it begins anew, with 1 g: otherwise that would look like a jump */
		pace = (struct pace){ .kept = pace.kept, .kept_time = pace.kept_time, .due = clock_ms(), .next = clock_ms(), .slow = 4096 * 16 };
	pace.there = id != ID ? 0 : off ? ASLEEP : AWAKE;
	if (pace.there != AWAKE)
		pace.sure = 0;
}

/* ---------- days ---------- */

static int days_in(uint32_t m, uint32_t y) { return m == 2 ? 28 + !(y % 4) : 30 + ((m ^ m >> 3) & 1); }

/* so many days before today */
static struct sum day_of(int ago)
{
	struct sum s = now;
	uint32_t y = now.date >> 16, m = DATE_MONTH(now.date), d = DATE_DAY(now.date);
	if (!ago || !now.date)
		return ago ? year[0] : now;
	while (ago--) {
		if (--d == 0) {
			m = m > 1 ? m - 1 : 12;
			y -= m == 12;
			d = (uint32_t)days_in(m, y);
		}
	}
	s = year[STEPS_AT(DATE(y, m, d))];
	if (s.date != DATE(y, m, d))
		s = (struct sum){ DATE(y, m, d), 0, 0 };
	return s;
}

/* the seconds since 2000, or since the player was switched on, if the clock is not set */
static uint32_t seconds(void)
{
	uint32_t t = REG(CLOCK_TIME);
	return clock_now() < 0 ? clock_ms() / 1000 : clock_days(REG(CLOCK_DATE)) * 86400 + (t >> 16 & 31) * 3600 + (t >> 8 & 63) * 60 + (t & 63);
}

/* Takes what is on show from what is being counted. While a walk goes on, wish.held is what is between the clock and the time since
 * the player was switched on: if that changes, somebody has set the clock, and the walk began as much earlier or later. */
static void look(void)
{
	struct wish *w = &steps.wish;
	int runs = w->bits & WALK_RUNS;
	uint32_t t = seconds(), apart = t - clock_ms() / 1000;
	if (steps_late()) {
		year[STEPS_AT(steps.today.date)] = (struct sum){ steps.today.date, steps.today.steps, steps.today.time };
		steps_day();
	} else if (now.date && now.date != steps.today.date) { /* midnight came while it was dark */
		load();
	}
	if (runs && apart - w->held + 2 > 4) {
		w->began += apart - w->held;
		w->held = apart;
		seal();
	}
	now = (struct sum){ steps.today.date, steps.today.steps, steps.today.time };
	walk = (struct sum){ 0, runs ? steps.today.walk_steps : w->held_steps, runs ? steps.today.walk_time : w->held_time };
	secs = (runs ? t : w->held) - w->began;
	t = (uint32_t)(clock_ms() - since);
	t = t < 500 ? 500 - t : 0;
	grown = 1024 - (int)(t * t / 245);
}

/* ---------- words and numbers ---------- */

static const char day_names[] = "Mon\0Tue\0Wed\0Thu\0Fri\0Sat\0Sun";
static const char month_names[] = "Jan\0Feb\0Mar\0Apr\0May\0Jun\0Jul\0Aug\0Sep\0Oct\0Nov\0Dec";

static char *put(char *to, const char *s)
{
	strcpy(to, s);
	return to + strlen(to);
}

static char *put_num(char *to, uint32_t n)
{
	num_str(to, n);
	return to + strlen(to);
}

/* v with one figure behind the point, or two */
static char *put_part(char *to, float v, int two)
{
	uint32_t n = (uint32_t)(v * (two ? 100 : 10) + 0.5f);
	to = put_num(to, n / (two ? 100 : 10));
	n %= two ? 100 : 10;
	*to++ = '.';
	if (two && n < 10)
		*to++ = '0';
	return put_num(to, n);
}

/* "Wed 30 Dec" */
static const char *date_str(char *s, uint32_t date)
{
	char *p = put(s, day_names + clock_days(date) % 7 * 4);
	*p++ = ' ';
	p = put_num(p, DATE_DAY(date));
	*p++ = ' ';
	put(p, month_names + (DATE_MONTH(date) - 1) % 12 * 4);
	return s;
}

/* "12 345" */
static const char *count_str(char *s, uint32_t n)
{
	char *p = s;
	if (n >= 1000) {
		p = put_num(p, n / 1000);
		num_str(p, n % 1000 + 1000);
		*p = ' '; /* instead of the 1 */
	} else {
		num_str(p, n);
	}
	return s;
}

/* n = 135: "135", or "2:15" */
static char *hours_str(char *s, uint32_t n, int hours)
{
	if (hours) {
		s = put_num(s, n / 60);
		*s++ = ':';
		n %= 60;
		if (n < 10)
			*s++ = '0';
	}
	return put_num(s, n);
}

/* "0:17", "1:02:45" */
static const char *time_of(char *s, uint32_t secs)
{
	char *p = s;
	if (secs >= 3600) {
		p = hours_str(s, secs / 60, 1);
		*p++ = ':';
		if (secs % 60 < 10)
			*p++ = '0';
		put_num(p, secs % 60);
	} else {
		hours_str(s, secs, 1);
	}
	return s;
}

#define MINUTES(time) ((float)(time) * (STEPS_TIME / 60000.0f))

/* How far that was, in km or miles. Who walks faster makes longer steps, too: 110 a minute are 0.415 of the height long, and the
 * others in proportion. */
static float way(const struct sum *s)
{
	float n = (float)(s->steps >> 8), m = s->time ? n * n / MINUTES(s->time) * steps.wish.height * (0.415f / 110 / 100) : 0;
	return m / (steps.wish.bits & MILES ? 1609.344f : 1000);
}

/* Energy in kcal: 100 steps a minute take three times what resting does, and each ten more once more as much. */
static uint32_t energy(const struct sum *s)
{
	float t = MINUTES(s->time), met = (float)(s->steps >> 8) / 10 - 7 * t;
	return (uint32_t)((met < 2.3f * t ? 2.3f * t : met) * steps.wish.weight / 60);
}

static const char *unit(void) { return steps.wish.bits & MILES ? "miles" : "km"; }

/* ---------- parts of the pages ---------- */

/* before: so many halves of it are left of x */
static __attribute__((noinline)) void text(int x, int y, const struct font *f, const char *s, uint16_t c, int before)
{
	g_text(f, x - g_width(f, s) * before / 2, y, s, c);
}

/* the buttons of a walk: M ends it if there is one, and what Play does */
static void buttons(int ends, const struct icon *sign, const char *play)
{
	if (ends)
		ui_button(3, 126, &k_menu, "End");
	ui_button(-3, 126, sign, play);
}

#define GREEN(c) ((c) >> 5 & 63) /* what of a color is brightest to the eye */
static uint16_t faint; /* a day that did not reach the goal: clear on the ground, 3 to 1 at least, but it does not shine */

static void tabs(void)
{
	for (int i = 0; i < PAGES && g_hit(143, 17); i++)
		sign(SIGNS + i, 117 + i * 410, 147 * 16, 87, 11, i == page ? T->accent : g_mix(T->bg2, T->dim, paper ? 12 : 10), i == page ? 3 : 0);
}

static void column(int x, int y, const struct font *f, const char *value, const char *what)
{
	text(x, y, f, value, T->text, 1);
	text(x, y + 14, &f_body, what, T->dim, 1);
}

static int wider(const char *value, const char *what)
{
	int a = g_width(&f_body, value), b = g_width(&f_body, what);
	return a > b ? a : b;
}

/* clockwise from the top, 65536 is a turn */
static int angle(int x, int y)
{
	int a = __builtin_abs(x), b = __builtin_abs(y), t = (a < b ? a : b) * 1024 / ((a < b ? b : a) + 1);
	t = t * (8192 + (2845 * (1024 - t) >> 10)) >> 10;
	t = a < b ? t : 16384 - t;
	t = y > 0 ? 32768 - t : t;
	return x < 0 ? 65536 - t : t;
}

#define TOP 15 /* its glow begins there */
enum { AWAY = 42 * 16, BAND = 4 * 16 + 4 }; /* of the ring: its radius and half its width, in 16ths of a pixel */

/* 1024 = once round. The band shines most where it is growing, and has its head there. */
static void ring(int cy, int part)
{
	int end = part * 64, hx = right(AWAY, end), hy = down(AWAY, end), reach = (AWAY + BAND + HALO) / 16;
	for (int y = -reach; y < reach; y++) {
		uint16_t *p = g_line(cy + y);
		for (int x = -reach; p && x < reach; x++) {
			int u = x * 16 + 8, v = y * 16 + 8, d = __builtin_abs(root(u * u + v * v) - AWAY) - BAND, tail;
			uint16_t *to = &p[64 + x];
			if (d >= HALO)
				continue;
			if (d < 8)
				mix(to, T->surface, d < -8 ? 16 : 8 - d);
			if (!part)
				continue;
			tail = end - angle(u, v);
			if (tail < 0 && part < 1024) { /* there it is not yet: how far from its ends? */
				int a = root((u - hx) * (u - hx) + (v - hy) * (v - hy)), b = root(u * u + (v + AWAY) * (v + AWAY));
				d = (a < b ? a : b) - BAND;
				tail = a < b ? 0 : end;
			}
			tail &= 65535;
			if (d < HALO && !paper) {
				int e = HALO - (d < 0 ? 0 : d);
				mix(to, T->accent, e * e * 5 >> 11);
			}
			if (d < 8)
				mix(to, g_mix(T->glow, T->accent, tail >> 11 > 16 ? 16 : tail >> 11), d < -8 ? 16 : 8 - d);
		}
	}
	if (part) {
		struct line head = { hx + 1024, cy * 16 + hy, 0, 0, 0, 0, 0, 0 };
		draw(&head, 1, head.x / 16 - 3, head.y / 16 - 3, 6, 6, 40, T->text, 0);
	}
}

/* ---------- the pages ---------- */

static const char *day_str(char *s, uint32_t date)
{
	return !back ? pace.there == ASLEEP ? "Counting is off" : date ? "Today" : "Set the clock" : back == 1 ? "Yesterday" : date_str(s, date);
}

static void scene_day(void)
{
	char s[24];
	struct sum d = day_of(back);
	uint32_t m = (uint32_t)MINUTES(d.time);
	int done = d.steps >= steps.wish.goal;
	const struct icon *i = done ? &s_check : &s_steps;
	ui_status(day_str(s, d.date), T->dim);
	ring(67, (int)((uint64_t)d.steps * (uint32_t)grown / steps.wish.goal));
	g_icon(i, 64 - i->w / 2, 39 - (int)(now.steps >> 8 & 1), done ? T->accent : T->dim);
	figures(count_str(s, d.steps >> 8), 64, 67, 27, 66, T->text, 4);
	count_str(put(s, "/ "), steps.wish.goal >> 8);
	text(64, 82, &f_body, s, T->dim, 1);
	put_part(s, way(&d), 0);
	column(23, 114, &f_bold, s, unit());
	hours_str(s, m, m >= 100);
	column(64, 114, &f_bold, s, m < 100 ? "min" : "hours");
	num_str(s, energy(&d));
	column(105, 114, &f_bold, s, "kcal");
}

/* instead of a page: what is missing for it */
static void missing(int y, const struct icon *i, const char *what, const char *why)
{
	ui_status("Steps", T->dim);
	ring(y, 0);
	g_icon(i, 64 - i->w / 2, y - i->h / 2, T->dim);
	text(64, y + 49, &f_body, what, T->text, 1);
	text(64, y + 63, &f_body, why, T->text, 1);
}

/* Seven days, the last one on the right; the one on show in white, and those that shine reached the goal. Behind each one is the way
 * to it, as in the ring. */
static void scene_week(void)
{
	enum { FOOT = 122, TALL = 80 }; /* of the bars */
	char s[24];
	struct sum d[7], *at = &d[back % 7];
	uint32_t most = steps.wish.goal + steps.wish.goal / 8;
	for (int i = 0; i < 7; i++) {
		d[i] = day_of(back / 7 * 7 + i);
		most = d[i].steps > most ? d[i].steps : most;
	}
	ui_status(day_str(s, at->date), T->dim);
	text(64, 20, &f_bold, count_str(s, at->steps >> 8), T->text, 1);
	int goal = FOOT - (int)((uint64_t)steps.wish.goal * TALL / most);
	for (int x = 6; x < 122; x += 4)
		g_rect(x, goal, 2, 1, T->dim);
	for (int i = 0; i < 7; i++) {
		int x = 112 - i * 16, high = (int)((uint64_t)d[i].steps * TALL / most) * grown >> 6, done = d[i].steps >= steps.wish.goal;
		g_rrect(x - 4, goal - 4, 9, FOOT - goal + 9, 4, T->surface);
		if (d[i].steps) {
			struct line l = { x * 16 + 8, FOOT * 16 - high, 0, 0, 0, high, 0, high };
			draw(&l, 1, x - 4, FOOT - 4 - high / 16, 9, high / 16 + 8, 68, &d[i] == at ? T->text : done ? T->accent : faint, done ? 4 : 0);
		}
		s[0] = d[i].date ? day_names[clock_days(d[i].date) % 7 * 4] : 0;
		s[1] = 0;
		text(x, FOOT + 6, &f_body, s, &d[i] == at ? T->accent : T->dim, 1);
	}
	if (!keeps) {
		text(54, 66, &f_body, "With an SD card,", T->text, 1);
		text(54, 81, &f_body, "each day is saved", T->text, 1);
	}
}

/* The month of the day on show: the more steps, the larger. Its four to six weeks share the height. Days to come are small. */
static void scene_month(void)
{
	char s[24];
	struct sum at = day_of(back);
	uint32_t from = WEEK_BEGINS, first = at.date - DATE_DAY(at.date) + 1, before = (clock_days(first) + 7 - from) % 7, days = (uint32_t)days_in(DATE_MONTH(at.date), at.date >> 16);
	int high = 76 / (int)((before + days + 6) / 7), r = high > 16 ? 7 : high / 2 - 1, most = r * 16 - 20;
	ui_status(day_str(s, at.date), T->dim);
	text(64, 20, &f_bold, count_str(s, at.steps >> 8), T->text, 1);
	for (int i = 0; i < 7; i++) {
		s[0] = day_names[((uint32_t)i + from) % 7 * 4];
		s[1] = 0;
		text(13 + i * 17, 36, &f_body, s, T->dim, 1);
	}
	for (uint32_t i = 0; i < days; i++) {
		int place = (int)(before + i), x = 13 + place % 7 * 17, y = 51 + high / 2 + place / 7 * high;
		uint32_t date = first + i;
		struct sum *d = date == now.date ? &now : &year[STEPS_AT(date)];
		int part = d->date == date ? (int)((uint64_t)d->steps * (uint32_t)most / steps.wish.goal) : 0, done = part >= most, half = date > now.date ? 3 : r;
		struct line l = { x * 16, y * 16, 0, 0, 0, 0, 0, 0 };
		g_rrect(x - half, y - half, 2 * half, 2 * half, half, T->surface);
		if (part || date == at.date)
			draw(&l, 1, x - 7, y - 7, 14, 14, 20 + (done ? most : part) * grown / 1024, date == at.date ? T->text : done ? T->accent : faint, done ? 4 : 0);
	}
	text(64, 128, &f_body, "Bright: goal reached", T->dim, 1);
}

/* Steps in the snow, on a winding way from left to right. The last one is new, and with each step they change sides. */
static void trail(int y, int n)
{
	for (int i = 0; i < 9; i++) {
		int side = (i + n) & 1 ? 60 : -60, t = i * 7000 + 9000, up = -sine(t + 16384) >> 9;
		struct line l[2] = { { (14 + i * 12) * 16, y * 16 + (sine(t) >> 7) + side, 0, 0, 80, -up, 0, 82 } };
		l[1] = l[0];
		l[1].x -= 76;
		l[1].y += up;
		l[1].bx = l[1].by = l[1].length = 0;
		draw(l, 2, l[0].x / 16 - 7, l[0].y / 16 - 4, 14, 8, 34, g_mix(T->bg2, T->accent, i + 7), i == 8 ? 5 : 0);
	}
}

static void scene_walk(void)
{
	char s[24], length[12], each[12] = "-";
	uint32_t bits = steps.wish.bits;
	int runs = bits & WALK_RUNS, none = !(bits & WALK_BITS);
	float far = way(&walk);
	uint32_t pace_of = far > 0.05f ? (uint32_t)((float)secs / far) : 0;
	ui_status(runs || none ? "Walk" : bits & WALK_HELD ? "Pause" : "Last walk", T->dim);
	figures(time_of(s, none ? 0 : secs), 64, 41, 34, 116, runs ? T->text : T->dim, runs ? 5 : 0);
	trail(77, none ? 0 : (int)(walk.steps >> 8));
	if (none) {
		text(64, 96, &f_bold, "Go for a walk", T->text, 1);
		text(64, 111, &f_body, "distance and speed", T->dim, 1);
		buttons(0, &k_play, "Start");
		return;
	}
	put_part(length, far, far < 10);
	if (pace_of && pace_of < 6000)
		time_of(each, pace_of);
	const char *what = bits & MILES ? "per mile" : "per km";
	int left = wider(length, unit()), right = wider(each, what); /* what is between them is for the steps */
	column(6 + left / 2, 96, &f_body, length, unit());
	column(64 + (left - right) / 2, 96, &f_body, count_str(s, walk.steps >> 8), "steps");
	column(LCD_W - 6 - right / 2, 96, &f_body, each, what);
	buttons(bits & WALK_HELD, runs ? &k_pause : &k_play, runs ? "Pause" : bits & WALK_HELD ? "Go on" : "Start");
}

#define INCHES(cm) (((uint32_t)(cm) * 200 / 254 + 1) / 2)

static void scene_choices(void)
{
	static const char names[][9] = { "Counting", "Goal", "Height", "Weight", "Units" };
	char s[24];
	int miles = steps.wish.bits & MILES;
	uint32_t h = INCHES(steps.wish.height);
	ui_status("Steps", T->dim);
	for (int i = 0; i < ROWS_ALL; i++) {
		int y = 21 + i * 20, sel = i == row;
		if (i == COUNTING)
			put(s, steps.wish.bits & OFF ? "Off" : "On");
		else if (i == GOAL)
			count_str(s, steps.wish.goal >> 8);
		else if (i == HEIGHT && miles)
			put(put_num(put(put_num(s, h / 12), "'"), h % 12), "\"");
		else if (i == HEIGHT)
			put(put_num(s, steps.wish.height), " cm");
		else if (i == WEIGHT)
			put(put_num(s, miles ? (steps.wish.weight * 2205u + 500) / 1000 : steps.wish.weight), miles ? " lb" : " kg");
		else
			put(s, miles ? "miles" : "km");
		if (sel)
			ui_mark(y);
		ui_row(y, 0, names[i], sel && edit ? "" : s, sel);
		if (sel && edit) {
			text(111, y + 2, &f_body, s, T->sel_text, 2);
			for (int k = 0; k < 3; k++) { /* up and down */
				g_rect(116 - k, y + 6 + k, 2 * k + 1, 1, T->sel_text);
				g_rect(116 - k, y + 15 - k, 2 * k + 1, 1, T->sel_text);
			}
		}
	}
	if (row == COUNTING)
		put(s, steps.wish.bits & OFF ? "Nothing is counted" : "All day, in a pocket");
	else if (row == GOAL)
		put(s, "steps every day");
	else if (row == HEIGHT)
		put(put_num(put(s, "A step: "), (uint32_t)(steps.wish.height * 0.415f / (miles ? 2.54f : 1) + 0.5f)), miles ? " inches" : " cm");
	else if (row == WEIGHT)
		put(s, "for the kcal");
	else
		put(s, miles ? "Miles, feet, pounds" : "km, cm and kg");
	text(64, 125, &f_body, s, T->dim, 1);
}

/* ---------- the motion itself, for whoever improves the counting ---------- */

/* What the counter sees whenever it looks: x, y, z, and when. That begins with KEY_FWD, which no button gives here but a list of them
 * does (trial.h), and goes on for two minutes. tools/player.py finds it in memory afterwards, by its name. It lies where the
 * player's own sounds are made, which are silent meanwhile, and in what is left of the room for variables. */
struct look { int16_t x, y, z; uint16_t ms; };
#define FIRST ((SHARED_BUF - 32) / sizeof(struct look))
#define MORE  900
#define ALL   (FIRST + MORE)
struct tape {
	char name[16];
	uint32_t n, first; /* so many there are, and so many of them here at most.. */
	uint32_t steps;    /* 256ths, counted meanwhile */
	uint32_t more;     /* ..the others there */
	struct look at[FIRST];
};
#define TAPE ((struct tape *)(void *)shared_buf)
static struct look more[MORE];
static uint32_t taken; /* the last look that is in it: pace.next then */

static void take(void)
{
	uint32_t n = TAPE->n;
	if (pace.next == taken || n == ALL)
		return;
	taken = pace.next;
	*(n < FIRST ? &TAPE->at[n] : &more[n - FIRST]) = (struct look){ pace.raw[0], pace.raw[1], pace.raw[2], (uint16_t)clock_ms() };
	TAPE->n++;
	TAPE->steps = steps.today.steps - now.steps;
}

static void record(void)
{
	if (feed_also || sounding() || !pace.there)
		return;
	memset(TAPE, 0, sizeof(*TAPE));
	strcpy(TAPE->name, "Nocturne motion");
	TAPE->first = FIRST;
	TAPE->more = (uint32_t)(uintptr_t)more;
	page = RECORD;
	look(); /* and not again until it ends */
	taken = pace.next;
	feed_also = take;
}

static void scene_record(void)
{
	char s[24];
	uint32_t n = TAPE->n / 25;
	ui_status("Motion", T->dim);
	figures(time_of(s, n), 64, 60, 34, 116, T->text, 5);
	text(64, 100, &f_body, TAPE->n < ALL ? "Walk with me" : "Plug me in", T->text, 1);
}

static void scene(void)
{
	static void (*const pages[])(void) = { scene_day, scene_week, scene_month, scene_walk, scene_choices };
	paper = GREEN(T->bg) > GREEN(T->text);
	faint = g_mix(T->bg2, T->accent, GREEN(T->accent) < 40 ? 12 : 9);
	if (page == RECORD) {
		scene_record();
	} else if (!pace.there) {
		missing(74, &i_steps, "This player has no", "motion sensor");
	} else {
		if (now.date || (page != WEEK && page != MONTH))
			pages[page]();
		else
			missing(65, &i_clock, "Set the clock", "to see your days");
		tabs();
	}
}

/* ---------- keys ---------- */

/* A pause: what it was until now is put by. */
static void hold(uint32_t t)
{
	struct wish *w = &steps.wish;
	w->held_steps = steps.today.walk_steps;
	w->held_time = steps.today.walk_time;
	w->held = t;
	w->bits ^= WALK_RUNS | WALK_HELD;
}

/* Play begins it, stops it, and lets it go on. It is over only after a pause: a button that is pressed in a pocket does no harm. */
static void walk_key(int k)
{
	struct wish *w = &steps.wish;
	int held = w->bits & WALK_HELD;
	if (k == KEY_MENU && held) {
		w->bits ^= WALK_HELD | WALK_OVER;
	} else if (k != KEY_PLAY) {
		return;
	} else if (w->bits & WALK_RUNS) {
		hold(seconds());
	} else {
		steps.today.walk_steps = held ? walk.steps : 0;
		steps.today.walk_time = held ? walk.time : 0;
		w->began = seconds() - (held ? secs : 0);
		w->held = seconds() - clock_ms() / 1000;
		w->bits = (uint8_t)((w->bits & ~WALK_BITS & ~OFF) | WALK_RUNS); /* nobody wants a walk that does not count */
		if (pace.there != AWAKE)
			sensor();
	}
	save();
}

static uint8_t within(int v, int least, int most) { return (uint8_t)(v < least ? least : v > most ? most : v); }
#define EACH 500 /* steps from one goal to the next */

static void choice_key(int k)
{
	int up = k == KEY_MENU || k == KEY_NEXT ? 1 : -1;
	struct wish *w = &steps.wish;
	if (k == KEY_PLAY) {
		if (row == COUNTING) {
			w->bits ^= OFF;
			sensor();
		} else if (row == UNITS) {
			w->bits ^= MILES;
		} else {
			edit = !edit;
		}
		if (!edit)
			save();
	} else if (!edit) {
		row = (row + ROWS_ALL - up) % ROWS_ALL;
	} else if (row == GOAL) {
		w->goal = (uint32_t)within((int)(w->goal / (EACH << 8)) + up, GOAL_LEAST / EACH, GOAL_MOST / EACH) * (EACH << 8);
	} else if (row == HEIGHT) {
		w->height = within(w->bits & MILES ? ((int)INCHES(w->height) + up) * 254 / 100 : w->height + up, CM_LEAST, CM_MOST);
	} else {
		w->weight = within(w->weight + up, KG_LEAST, KG_MOST);
	}
	seal();
}

static int key(int k)
{
	if (k == KEY_FWD)
		record();
	if (page == RECORD) { /* nothing ends it. But "Plug it in" may have been on the screen */
		app_draw(0, LCD_H);
		return 1;
	}
	if (k == KEY_BACK && !edit)
		return 0;
	if (!pace.there)
		return 1;
	if (edit && k == KEY_BACK)
		k = KEY_PLAY; /* the value is right */
	if (!edit && (k == KEY_NEXT || k == KEY_PREV)) {
		page = (page + (k == KEY_NEXT ? 1 : PAGES - 1)) % PAGES;
		since = clock_ms();
	} else if (page == CHOICES) {
		choice_key(k);
	} else if (page == WALK) {
		walk_key(k);
	} else {
		back = k == KEY_PLAY ? 0 : k == KEY_MENU ? back + (back < 364) : back - (back > 0);
	}
	look();
	app_draw(0, LCD_H);
	return 1;
}

static void tick(void)
{
	static uint32_t t;
	uint32_t ms = clock_ms(), was = now.steps + walk.steps + secs, date = now.date;
	int grew = grown, other = keeps != place();
	if (ms - t < 60)
		return;
	t = ms;
	if (page == RECORD) {
		app_awake();
		app_draw(HDR_H, LCD_H - HDR_H);
		if (TAPE->n == ALL && usb_powered())
			power_leave(1);
		return;
	}
	if (other) /* a card has come or gone, and its days with it */
		load();
	look();
	if (other || date != now.date) /* the title, too */
		app_draw(0, LCD_H);
	else if (grew != grown || was != now.steps + walk.steps + secs)
		app_draw(TOP, 144 - TOP);
}

static int open(void)
{
	opened = 1;
	look();
	sensor(); /* a second chance for one that did not answer at the start */
	load();
	since = clock_ms();
	grown = 0;
	if (steps.wish.bits & (WALK_RUNS | WALK_HELD))
		page = WALK;
	return 1;
}

/* When the program ends there is nearly nothing to do. But every start of the player ends it, too, without having opened it (main.c):
 * this is where counting begins. */
static void close(void)
{
	if (feed_also == take)
		feed_also = 0;
	if (edit)
		save();
	if (opened)
		return;
	if (!usable(&steps.wish))
		steps.wish = (struct wish){ .goal = 8000 << 8, .height = 170, .weight = 70, .mark = MARK, .bits = set.region == AMERICA ? MILES : 0 };
	if (steps.today.sum != steps_sum(&steps.today))
		memset(&steps.today, 0, sizeof(steps.today));
	seal();
	sensor();
	if (!pace.there)
		return;
	int cold = !steps.wish.news || !steps.today.date;
	if (cold) {
		load();
		if (!steps.wish.news)
			steps.wish.news = 1; /* nobody has chosen anything: those in a file have more */
	}
	pace.kept = steps.today.steps; /* all of that is in the file, or nearly.. */
	pace.kept_time = steps.today.time;
	if (!cold)
		pace.kept -= !!pace.kept; /* ..so that it is written once more */
	if (steps.wish.bits & WALK_RUNS) { /* a walk goes on after a restart, but not while the player is off */
		if (cold)
			hold(steps.wish.began + steps.today.walk_time * STEPS_TIME / 1000);
		else
			steps.wish.held = seconds() - clock_ms() / 1000;
		seal();
	}
	steps_day();
}

APP_HEAD app_steps = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 0 };
