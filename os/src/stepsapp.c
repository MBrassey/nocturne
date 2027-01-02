/* Steps. Three places side by side, changed with Prev and Next: a day, first of all today; a walk of its own; and what can be chosen. In the first
 * two VOL leads back in time and M forward again. Play shows the month of the day on show, and then that day again. What is always there of it, and
 * counts: steps.c. See app.h; why it looks as it does is told in docs/dev/steps.md.
 *
 * The program is larger than its place in memory. Five parts of it take turns there, behind what is always needed: the day (steps_day.h), the month
 * (steps_month.h), the walk (steps_walk.h), what can be chosen (steps_goal.h), and the file, the sensor and the start of the player (steps_file.h).
 * They do not know each other: the linker makes sure. */
#include <string.h>
#include "app.h"
#include "alarm.h"
#include "chime.h"
#include "keys.h"
#include "library.h"
#include "load.h"
#include "player.h"
#include "powermenu.h"
#include "radio.h"
#include "sd.h"
#include "settings.h"
#include "steps.h"
#include "tapes.h"
#include "tilt.h"
#include "wires.h"
#include "ui.h"
#define NEON_PEN { 3, 30, 3, 30, 0 } /* the point in "3.4" */
#define NEON_FIRST PENS, PENS + 1
#define NEON_POINT SIGNS
#define NEON_DRAWN
#include "neon.h"
#include "solid.h"
#include "names.h"

static __attribute__((noinline)) void mix(uint16_t *p, uint16_t c, int k) { *p = g_mix(*p, c, k); }

enum { A_DAY, A_MONTH, A_WALK, A_GOAL, A_FILE };
static uint8_t part_in; /* the one that is there, + 1 */
#ifdef SIM
void sim_must(int ok, const char *what);
int sim_part(void);
#define PART(which) __attribute__((noinline))
#define ALSO(which)
#define CONST(which)
static int at_work; /* so many functions of a part are running: no other part may take its place meanwhile */
static void leaves(const int *here) { at_work -= *here; }
#define HERE(which) \
	sim_must(part_in == A_##which + 1, "a part of Steps that is not there"); \
	__attribute__((cleanup(leaves), unused)) const int here_ = (at_work++, 1)
#else
#define PART(which) __attribute__((noinline, section(".stepsapp_" #which))) /* a function that others call, */
#define ALSO(which) __attribute__((section(".stepsapp_" #which)))           /* one for the part itself, */
#define CONST(which) __attribute__((section(".stepsapp_" #which "_const"))) /* and its tables */
#define HERE(which) (void)0
#endif
/* a word that only this part needs, and has */
#define OWN(which, word) ({ static const char own_[] CONST(which) = word; own_; })

enum { TODAY, WALK, GOAL, PLACES_ALL, MONTH = PLACES_ALL, RECORD, NONE /* there is no sensor */ };
/* steps.wish.bits. A walk goes on, or is held, or is over and still to be seen. CHOSEN: somebody has been at the choices; TALL: or has told the height,
 * or was asked */
enum { OFF = 1, MILES = 2, WALK_RUNS = 4, WALK_HELD = 8, WALK_OVER = 16, WALK_BITS = 28, CHOSEN = 32, TALL = 64 };
#define EACH 500  /* steps from one goal to the next */
#define DAYS 416  /* no day has a place from here on, */
#define WALKS (PLACES - DAYS) /* but so many walks have */

struct sum { uint32_t date, steps, time, goal; }; /* as in struct day */
static uint32_t year[DAYS][2]; /* the last twelve months, as the file has them: how many steps, their goal in EACH, and the year; and the time they took */
static struct past { uint32_t number, began, secs, steps, time, meters; } past[WALKS]; /* the walks that are over (steps_file.h) */
static uint32_t walks;         /* the number of the last one; 0 = there was none */
static struct sum now, walk;   /* today, and the walk: what is on show. Counting goes on even while a picture is drawn */
static uint32_t secs;          /* since the walk began, with all breaks */
static uint8_t page, to;       /* to: where a button leads */
static uint8_t opened, row, edit; /* edit: the row's value is being changed, ASKED: on a page of its own; */
static uint8_t setting;        /* or the goal, in the ring of the day. 2: that was the player's own idea, 3: and has been changed */
static uint8_t unsaved;        /* what was chosen has to go into the file, as soon as it is on the display */
static int back;               /* the day on show: so many before today */
static int ago;                /* the walk on show: 0 = the one that goes on, or can begin */
static uint32_t keeps;         /* the storages that these days are from: place() */
static uint32_t since;         /* when the page was opened */
static uint32_t moment;        /* the time on show: a picture is drawn in pieces, and all of them tell the same */
static int pull_x, pull_y;     /* what pulls, to the right and down on the display: 4096 = 1 g */
static int down_x, down_y;     /* and which way that is, more calmly: 256 long. The small glasses are drawn with.. */
static int lie_x, lie_y = 256; /* ..this: it follows when it makes a difference */
static uint32_t shown;         /* the figure on show: it follows what is counted, step by step */

static void seal(void)
{
	steps.today.goal = steps.wish.goal;
	steps.today.sum = steps_sum(&steps.today);
	steps.wish.sum = steps_sum(&steps.wish);
}

static int part(int which)
{
	if (part_in == which + 1)
		return 1;
	part_in = 0;
	player_fill();
#ifdef SIM
	sim_must(!at_work, "a part of Steps goes while it is at work");
	if (!sim_part())
		return 0;
#else
	extern uint8_t stepsapp_part[], __stepsapp_part_most[];
	static char name[] = "NOCSTEP0APP";
	name[7] = (char)('0' + which);
	if (!load(name, stepsapp_part, (uint32_t)__stepsapp_part_most))
		return 0;
#endif
	player_fill();
	part_in = (uint8_t)(which + 1);
	return 1;
}

/* ---------- days ---------- */

static int days_in(uint32_t m, uint32_t y) { return m == 2 ? 28 + !(y % 4) : 30 + ((m ^ m >> 3) & 1); }

static struct sum day_at(uint32_t date)
{
	const uint32_t *d = year[STEPS_AT(date)];
	if (date == now.date)
		return now;
	return d[0] >> 25 == date >> 16 ? (struct sum){ date, (d[0] & 0x3ffff) << 8, d[1], (d[0] >> 18 & 127) * (EACH << 8) } : (struct sum){ date, 0, 0, 0 };
}

static uint32_t before(uint32_t date)
{
	uint32_t y = date >> 16, m = DATE_MONTH(date);
	if (DATE_DAY(date) > 1)
		return date - 1;
	m = m > 1 ? m - 1 : 12;
	y -= m == 12;
	return DATE(y, m, days_in(m, y));
}

/* so many days before today */
static uint32_t date_of(int days)
{
	uint32_t date = now.date;
	while (date && days--)
		date = before(date);
	return date;
}

static uint32_t goal_of(const struct sum *d) { return d->goal ? d->goal : steps.wish.goal; }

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
	if (runs && apart - w->held + 2 > 4) {
		w->began += apart - w->held;
		w->held = apart;
		seal();
	}
	now = (struct sum){ steps.today.date, steps.today.steps, steps.today.time, w->goal };
	walk = (struct sum){ .steps = runs ? steps.today.walk_steps : w->held_steps, .time = runs ? steps.today.walk_time : w->held_time };
	secs = (runs ? t : w->held) - w->began;
}

/* ---------- words and numbers ---------- */

static char *put_num(char *to, uint32_t n)
{
	num_str(to, n);
	return to + strlen(to);
}

/* "12 345" */
static const char *grouped(char *s, uint32_t n, int said)
{
	if (n < 1000) {
		num_str(s, n);
		return s;
	}
	char *p = put_num(s, n / 1000);
	if (said) { /* a space that does not end the number: in Arabic and Hebrew "8 320" would be read as two */
		*p++ = '\xe2';
		*p++ = '\x80';
	}
	num_str(p, n % 1000 + 1000);
	*p = said ? '\xaf' : ' '; /* instead of the 1 */
	return s;
}
#define count_str(s, n) grouped(s, n, 1) /* for a text */

/* v with one figure behind the point, or two if there is room for them */
static const char *part_str(char *s, float v)
{
	uint32_t by = v < 9.995f ? 100 : 10, n = (uint32_t)(v * (float)by + 0.5f);
	char *p = put_num(s, n / by);
	num_str(p, n % by + by);
	*p = '.'; /* instead of the 1 */
	return s;
}

#define MINUTES(time) ((float)(time) * (STEPS_TIME / 60000.0f))

/* How far that was, in meters. Who walks faster makes longer steps, too: 110 a minute are 0.415 of the height long, and the others in proportion. */
static float way(const struct sum *s)
{
	float n = (float)(s->steps >> 8);
	return s->time ? n * n / MINUTES(s->time) * steps.wish.height * (0.415f / 110 / 100) : 0;
}

/* and in km or miles */
static float far(float meters) { return meters / (steps.wish.bits & MILES ? 1609.344f : 1000); }
static const char *unit(void) { return steps.wish.bits & MILES ? "miles" : "km"; }

/* ---------- parts of the pages ---------- */

/* x: its middle */
static __attribute__((noinline)) void text(int x, int y, const char *s, uint16_t c)
{
	g_text(&f_body, x - g_width(&f_body, s) / 2, y, s, c);
}

/* 0 to 1024 between these two moments: slow, quick, slow */
static int ease(int t, int from, int to)
{
	t = t < from ? 0 : t > to ? 1024 : (t - from) * 1024 / (to - from);
	return (t * t >> 10) * (3072 - 2 * t) >> 10;
}

static int slide_x, slide_y;  /* the light of the chosen day slides: it is still that far from it */
static int was_back;          /* the day that led to the month */

/* another day, so many later */
static void go(int days)
{
	int n = back - days;
	back = n < 0 || !now.date ? 0 : n > 364 ? 364 : n; /* without the clock there is no other day */
}

/* clockwise from the top, 65536 is a turn */
static __attribute__((noinline)) int angle(int x, int y)
{
	int a = __builtin_abs(x), b = __builtin_abs(y), t = (a < b ? a : b) * 1024 / ((a < b ? b : a) + 1);
	t = t * (8192 + (2845 * (1024 - t) >> 10)) >> 10;
	t = a < b ? t : 16384 - t;
	t = y > 0 ? 32768 - t : t;
	return x < 0 ? 65536 - t : t;
}

/* How the player is held. down: the same more calmly, for what lies still; if it lies flat, nothing pulls along the display, and then down is its
 * lower edge. */
#define ONE_G 4096
static void held(int ms)
{
	pull_x += (tilt(pace.raw, 0) - pull_x) * ms / (ms + 60);
	pull_y += (tilt(pace.raw, 1) + ONE_G / 8 - pull_y) * ms / (ms + 60);
	int g = root(pull_x * pull_x + pull_y * pull_y) + 1;
	down_x += (pull_x * 256 / g - down_x) / 4;
	down_y += (pull_y * 256 / g - down_y) / 4;
}

/* Do the small glasses have to be drawn anew? */
static int lies_anew(void)
{
	static uint32_t last;
	if (moment - last < 100 || __builtin_abs(down_x - lie_x) + __builtin_abs(down_y - lie_y) < 10)
		return 0;
	last = moment;
	lie_x = down_x;
	lie_y = down_y;
	return 1;
}

static struct sum shown_day(void) { return day_at(date_of(back)); }

/* above and below what M and VOL change */
static void arrow(int y, int way)
{
	for (int i = 0; i < 5; i++)
		g_rect(64 - i, y + i * way, 2 * i + 1, 1, T->accent);
}

/* A day as a small round glass: as full as its goal was near, and what is in it lies level however the player is held. One that is full shines. */
static __attribute__((noinline)) void bead(int cx, int cy, int r, const struct sum *day, int chosen)
{
	uint32_t goal = goal_of(day);
	int done = day->steps >= goal, far = r + (done ? 5 : 1), top = r * 16 - (done ? 1024 : (int)((day->steps >> 8) * 1024 / (goal >> 8))) * r / 32;
	uint16_t c = g_mix(T->bg2, T->accent, 11);
	for (int y = -far; y < far; y++) {
		uint16_t *p = g_line(cy + y);
		for (int x = -far; p && x < far; x++) {
			int u = x * 16 + 8, v = y * 16 + 8, d = root(u * u + v * v) - r * 16;
			uint16_t *to = &p[cx + x];
			if (cx + x < 0 || cx + x >= LCD_W || d >= HALO)
				continue;
			if (done && !paper) {
				int e = HALO - (d < 0 ? 0 : d);
				mix(to, T->accent, e * e * 4 >> 11);
			}
			if (d >= 8)
				continue;
			int deep = (u * lie_x + v * lie_y) / 256 - top, k = d < -8 ? 16 : 8 - d, shine = chosen ? 12 : -(u + v) / 24; /* light from the upper left */
			mix(to, T->surface, k);
			if (d > -14 && !done)
				mix(to, T->accent, k * 3 / 16);
			if (day->steps && deep > -8) {
				int wet = deep > 8 ? 16 : deep + 8;
				uint16_t w = done ? g_mix(T->accent, T->text, shine < 0 ? 0 : shine > 9 && !chosen ? 9 : shine)
					: deep < 24 ? g_mix(c, T->text, 4) : g_mix(c, T->bg2, deep / 40 > 5 ? 5 : deep / 40);
				mix(to, w, wet * k / 16);
			}
		}
	}
}

/* The big variables that never have to be there at the same time: what the ring of a day has worked out (steps_file.h, steps_day.h), and the
 * recording of steps_goal.h. */
enum { AWAY = 40 * 16, BAND = 4 * 16 };   /* the radius of the ring's tube, and half its width, in 16ths of a pixel */
enum { REACH = 50, KEPT_X = 26, KEPT_Y = 42, KEPT_W = 76, KEPT_H = 44 };
struct look { int16_t x, y, z; uint16_t ms; };
#define MORE 900
static union {
	struct look more[MORE];
	struct {
		uint16_t ring[REACH][REACH];
		uint8_t kept[KEPT_H][KEPT_W / 2]; /* the figures in it */
	};
} big;

/* As in neon.h; but figures that stay the same while something moves around them are kept, and need not be made each time (steps_day.h) */
static void (*keeps_them)(int x, int y, int d); /* they are made, and are not to be seen yet: this gets each point of them */
static void draw(const struct line *l, int n, int left, int top, int w, int h, int wide, uint16_t c, int shine)
{
	shine >>= paper;
	for (int y = top - 6; y < top + h + 6; y++) {
		uint16_t *p = g_line(y), body = shine ? g_mix(c, T->glow, (y - top + 6) * 12 / (h + 12)) : c;
		for (int x = left < 6 ? 0 : left - 6; (p || keeps_them) && x < left + w + 6 && x < LCD_W; x++) {
			int d = 999;
			for (int i = 0; i < n; i++) {
				int e = distance(&l[i], x * 16 + 8, y * 16 + 8);
				d = e < d ? e : d;
			}
			d -= wide;
			if (d >= HALO)
				continue;
			if (keeps_them) {
				keeps_them(x, y, d);
				continue;
			}
			if (shine) {
				int e = HALO - (d < 0 ? 0 : d);
				mix(&p[x], T->accent, e * e * shine >> 11);
			}
			if (d < 8)
				mix(&p[x], body, d < -8 ? 16 : 8 - d);
		}
	}
}

enum { AIM, HEIGHT, WEIGHT, UNITS, COUNTING, ROWS_ALL, ASKED = 2 }; /* the rows of what can be chosen */
static int glide;    /* the light there slides: it is still that far from its row */
/* Of a walk: the steps on show, in 256ths, as the road runs evenly while they come in portions; so does the time, in ms; and so many full kilometers */
static int went, full_ones;
static uint32_t on_way;
enum { NOT_MINE = 2 }; /* what the parts say to a button that they do not know: Next and Previous lead to the place beside this one */

#define STEPS_KEEP PART(FILE)
#include "steps_keep.h"
#include "steps_file.h"
#include "steps_day.h"
#include "steps_month.h"
#include "steps_walk.h"
#include "steps_goal.h"

/* ---------- all of it ---------- */

static const struct { uint8_t part; void (*scene)(void); int (*key)(int k); void (*moves)(int ms); } places[] = {
	[TODAY] = { A_DAY, scene_day, day_key, day_moves },
	[WALK] = { A_WALK, scene_walk, walk_key, walk_moves },
	[GOAL] = { A_GOAL, scene_goal, list_key, goal_moves },
	[MONTH] = { A_MONTH, scene_month, month_key, month_moves },
	[RECORD] = { A_GOAL, scene_record, 0, record_moves },
	[NONE] = { A_GOAL, scene_none, 0, none_moves },
};

static int open_page(int which)
{
	page = (uint8_t)which;
	glide = 0;
	return part(places[which].part);
}

static void scene(void)
{
	paper = on_paper();
	places[page].scene();
}

static int key(int k)
{
	if (k == KEY_FWD) {
		if (page == NONE || feed_also || !PLACE_IS_FREE || !open_page(GOAL))
			return 1;
		record();
	} else if (page == NONE) {
		return k != KEY_BACK;
	} else if (page != RECORD) { /* nothing ends that. But "Plug me in" may have been on the screen */
		moment = clock_ms();
		to = page;
		int done = places[page].key(k);
		if (done == NOT_MINE && (k == KEY_NEXT || k == KEY_PREV))
			to = (uint8_t)((page + (k == KEY_NEXT ? 1 : PLACES_ALL - 1)) % PLACES_ALL);
		else if (!done || (done == NOT_MINE && k == KEY_BACK))
			return 0;
		if (to != page) {
			if (!open_page(to))
				return 0;
			since = moment;
		}
		look();
		if (unsaved & WALKED) /* it is seen at once, but when it is one of those before: see tick() */
			return 1;
	}
	app_draw(0, LCD_H);
	return 1;
}

static void tick(void)
{
	static uint32_t t;
	uint32_t ms = clock_ms();
	int gone = (int)(ms - t), other = keeps != place(), slides = glide | slide_x | slide_y;
	/* A card has come or gone, and its days with it; or it is midnight, or was while it was dark; or the sensor is silent, or back. While the motion
	 * is recorded no other part comes, and `now` stays what it was */
	if (page != RECORD && (unsaved || other || steps_late() || (now.date && now.date != steps.today.date) || !pace.there != (page == NONE))) {
		if (part(A_FILE))
			file_tick(other);
		if (!open_page(!pace.there ? NONE : page == NONE ? TODAY : page)) {
			app_busy = APP_OVER;
			return;
		}
		app_draw(0, LCD_H);
	}
	if (says)
		app_say(says);
	says = 0;
	if (gone < (slides ? 12 : 40))
		return;
	gone = gone > 100 ? 100 : gone;
	t = moment = ms;
	if (page != RECORD)
		look();
	held(gone);
	places[page].moves(gone);
}

static int open(void)
{
	opened = 1;
	look();
	if (!part(A_FILE))
		return 0;
	sensor(); /* a second chance for one that did not answer at the start */
	load_days();
	since = moment = clock_ms();
	held(1000);
	return open_page(!pace.there ? NONE : steps.wish.bits & (WALK_RUNS | WALK_HELD) ? WALK : TODAY);
}

/* When the program ends there is nearly nothing to do. But every start of the player ends it, too, without having opened it (shell/startup.c):
 * this is where counting begins. */
static void close(void)
{
	if (feed_also == take)
		feed_also = 0;
	if (opened && !unsaved && !edit && !setting)
		return;
	if (!part(A_FILE))
		return;
	if (opened)
		save();
	else
		begin();
}

APP_HEAD app_steps = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 0 };
