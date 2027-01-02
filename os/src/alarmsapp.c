/* Alarms: up to 24 of them, each with a time, its days, a sound and a volume of its own. The list has a switch for each; behind it is the page of
 * one, its sounds, and how loud it is. What rings is another program (ringapp.c). See alarms.h, app.h and docs/dev/clock.md. */
#include <stddef.h>
#include <string.h>
#define NO_POINT /* figures.h */
#include "app.h"
#include "alarm.h"
#include "alarmplay.h"
#include "alarms.h"
#include "audio.h"
#include "chime.h"
#include "figures.h"
#include "guard.h"
#include "air.h"
#include "keys.h"
#include "load.h"
#include "names.h"
#include "player.h"
#include "radio.h"
#include "settings.h"
#include "style.h"
#include "tapes.h"
#include "tunes.h"
#include "ui.h"

enum { LIST, ONE, SOUND, VOLUME, HEAR };
static int page, row, top, item, first_item, field, day, sound, first_sound; /* what is chosen on each of them */
static struct wake *w;            /* this one, and its song, as it is read or written: */
static struct track its FAR;
static char names_of[MOST + 2][48] FAR; /* the songs by their place in the file, as they are shown */
static uint32_t now;              /* this moment; 0: the clock is not set */
static uint32_t t_now, told_t, glide_t, key_t;
static int changed;               /* since it was written. 2: and the clock knows it already */
static int glides;                /* the switch of this row is on its way: 16 to 0 */
#define SONGS 0 /* the first row of that list, as nobody would look for it below six tunes. They are behind it */
static int opened, leaves;        /* somebody sees it; it ends as soon as its sound is over */
static int plays;                 /* one of these is to be heard: */
enum { NOTHING, A_TUNE, A_SONG };
static int heard, beat;           /* the song is; and how loud it is right now, 0 to 16 */
#define GLOW_NOW (beat * 3 / 16)

enum { A_TIME, A_DAYS, A_SOUND, A_EACH, A_VOL, A_RISE, A_REST, A_SKIP, A_DELETE, ITEMS };
#define TALL 39 /* a row of the list */
#define IN_SIGHT 3

/* All constants but the name of their part: nothing else can be done before they are there */
static int words(void)
{
#ifdef SIM
	return 1;
#else
	__attribute__((section(".stays"))) static const char part[] = "NOCALARWAPP";
	return load_by_strip(part, app_words, (uint32_t)__app_words_most);
#endif
}

/* ---------- what is kept ---------- */

static SMALL void not_kept(void) { app_say(no_save(own_file(ALARM_FILE))); }

static void save(void)
{
	if (changed == 1)
		alarms_next();
	if (!changed)
		return;
	changed = 0;
	table.mark = TABLE;
	if (!table_save() && opened == 1) { /* the clock knows the next one all the same: to say it once is enough */
		not_kept();
		opened = 2;
	}
}

/* What the one alarm of an earlier version was; or, where no file can be kept, the only one that the registers know */
static void take_over(void)
{
	static const uint8_t days[] = { 0, 127, 31, 96 }, tunes_then[] = { NOCTURNE, BELLS, BEEPS, FIRST_LIGHT }, loud[] = { 24, 30, 12, 24 };
	uint32_t bits = REG(CLOCK_BITS) & 255, at = REG(CLOCK_ALARM), minute = (uint32_t)minute_of(at), on = REG(CLOCK_CTL) & 2;
	static FIL f FAR;
	uint16_t then[4];
	UINT n;
	if (!(bits & ALARM_KNOWN)) { /* the battery was empty */
		if (own_open(&f, CLOCK_FILE, FA_READ) != FR_OK)
			return;
		n = f_read(&f, then, sizeof(then), &n) == FR_OK && n == sizeof(then);
		f_close(&f);
		if (!n || !(then[KEPT_BITS / 2] & ALARM_KNOWN) || then[KEPT_ALARM / 2] >= DAY_MIN)
			return;
		minute = then[KEPT_ALARM / 2];
		bits = then[KEPT_BITS / 2] & 255;
		on = then[KEPT_BITS / 2] & KEPT_ON;
	} else if (bits & ALARM_LAID) {
		if (on) /* nothing is written for that: it stays where it is until somebody changes something */
			only(registered(NEVER));
		return;
	} else {
		minute += DAY_MIN - (at & 63) * 3; /* it was put off so often */
	}
	w = &table.a[0];
	*w = usual;
	table.n = 1;
	w->at = (uint16_t)(minute % DAY_MIN);
	w->on = on != 0;
	w->days = days[bits >> 2 & 3];
	w->tune = tunes_then[bits >> 4 & 3];
	w->vol = loud[bits >> 6];
	once(w, looked());
	changed = 1;
}

/* a place in the file that no alarm needs */
static uint32_t free_place(void)
{
	uint32_t at = 1;
	for (int i = 0; i < table.n; i++)
		if (table.a[i].song == at)
			at++, i = -1;
	return at;
}

static SMALL void song_is(const char *dir, const char *name)
{
	strcpy(file_dir, dir);
	strcpy(file_name, name);
}

/* file_name in file_dir wakes with this one */
static void take(uint32_t secs)
{
	uint32_t at = free_place();
	memset(&its, 0, sizeof(its));
	strcpy(its.dir, file_dir);
	strcpy(its.name, file_name);
	if (!alarm_file(1, at, &its, sizeof(its))) {
		not_kept();
		return;
	}
	w->song = (uint8_t)at;
	w->secs = (uint16_t)secs;
	w->each = w->lost = 0;
	pretty_name(names_of[at], sizeof(names_of[0]), file_name);
	changed = 1;
}

/* reads the song of this one; 0 = it has none, or it is not there */
static int its_song(const struct wake *a)
{
	static FIL f FAR;
	static char path[520] FAR;
	if (!a->song || !track_read(a->song, &its))
		return 0;
	path_join(path, its.dir, its.name);
	return f_open(&f, path, FA_READ) == FR_OK && f_close(&f) == FR_OK;
}

/* What it is called: the song, or its folder. One that is missing says so here, and not in the morning. */
static void name_song(const struct wake *a)
{
	char *to = names_of[a->song];
	if (!a->song)
		return;
	int there = its_song(a);
	const char *folder = strrchr(its.dir, '/');
	if (!there || a->lost)
		*to = 0; /* its_name() */
	else
		pretty_name(to, sizeof(names_of[0]), its.name);
	if (there && !a->lost && a->each && folder && folder[1] && strlen(folder) < sizeof(names_of[0]))
		strcpy(to, folder + 1);
}

/* by the time of the day; `w` stays the same one */
static void in_order(void)
{
	for (int i = 1; i < table.n; i++)
		for (struct wake *a = &table.a[i], b; a > table.a && a[-1].at > a->at; a--) {
			b = *a;
			*a = a[-1];
			a[-1] = b;
			w += w == a ? -1 : w == a - 1;
		}
}

/* ---------- what is heard ---------- */

/* A tune, the song file_name, or nothing any more. Music that plays ends for it, and Home asks whether it is to go on; the radio only stands still,
 * unless it is for a song. */
static void hear(int what)
{
	if (!(what | plays))
		return;
	if (what && ask_tape())
		what = NOTHING;
	int air = radio_state != RADIO_OFF;
	if (chime_n >= 0)
		chime_n = CHIME_END;
	if (!aside.there && what) {
		aside.sounds = (uint8_t)(playing ? 1 : air && !air_paused ? 2 : 0);
		swap();
	}
	if (air && aside.sounds == 2 && air_paused == !what) {
		ringing = THEN_SOUND; /* that is how the shell does it when something rings */
		app_song(!what);
		ringing = 0;
	}
	heard = beat = 0;
	plays = what;
	if (what == A_SONG)
		page == HEAR ? play_it(file_dir, file_name, 0) : play_it(its.dir, its.name, w->secs);
	else if (playing)
		app_song(0);
}

/* The player has its own song again, and its volume. */
static void done(void)
{
	swap();
	cut_song = radio_state == RADIO_OFF ? aside.sounds : 0;
	own_volume();
	settings_save();
}

static void hear_tick(void)
{
	int n = loud_now();
	if (!plays && aside.there && !playing)
		done();
	if (!plays || (playing ? plays == A_TUNE : plays == A_SONG)) /* that is still to end; or it has ended, or could not be played */
		return;
	if (plays == A_TUNE && chime_n < 0)
		sing(page == SOUND ? sound - 1 : TUNE(w));
	audio_volume(for_ears(level(w->vol, 0, 0)));
	heard |= n > 0;
	beat = n > beat ? n : beat * 7 / 8;
}

/* ---------- words ---------- */

static SMALL void text(int x, int y, const char *s, uint16_t c, int before)
{
	g_text(&f_body, x - g_width(&f_body, s) * before / 2, y, s, c);
}

static int missing(const struct wake *a) { return a->song && !*names_of[a->song]; }
static const char *its_name(const struct wake *a) { return missing(a) ? "Song missing" : a->song ? names_of[a->song] : tune_names[TUNE(a)]; }

/* the day of the week */
static __attribute__((noinline)) void day_word(char *to, uint32_t then, int form) { put_word(to, MONDAY + (int)(then / DAY_MIN % 7), form); }

/* how long until then, or the day */
static const char *until(char *s, uint32_t then)
{
	char t[TR_ROOM];
	uint32_t wait = then - now;
	if (then == NEVER)
		return "Off";
	if (wait >= DAY_MIN) {
		day_word(t, then, tape_on ? SHORT : ALONE);
		tr_put(s, "On _", t);
	} else if (wait < 60) {
		tr_num(s, "In _ min", wait);
	} else {
		tr_num(s, "In _ h _ min", wait / 60);
		char *end = tr_num(s, s, wait % 60);
		if (tape_on)
			no_last_word(s, end);
	}
	return s;
}

static const char *which_day(const struct wake *a) { return next_of(a, now) / DAY_MIN == now / DAY_MIN ? "Today" : "Tomorrow"; }

/* ---------- parts of the pages ---------- */

static SMALL void title(const char *s)
{
	style_waves();
	ui_status(s, T->dim);
}
static SMALL void one_button(const char *s) { ui_button(0, KEY_Y, &k_play, s); }

/* a line with round ends, w long, r to each side in 16ths of a pixel; or, with no length, a disc */
static SMALL void pill(int x, int y, int wide, int r, uint16_t c, int shine)
{
	struct line l = { x * 16, y * 16, 0, 0, wide * 16, 0, 0, wide * 16 };
	draw(&l, 1, y - (r >> 4), r >> 3, r, c, shine);
}

/* on: 0 = off, to 16; between them it glides. In the light of the chosen row it is the other way round: dark when it is on */
static void lever(int x, int y, int on, int sel)
{
	uint16_t off = sel ? g_mix(T->sel, T->sel_text, 4) : g_mix(T->bg2, T->dim, 6), knob = paper ? T->bg : T->text;
	pill(x, y, 12, 7 * 16, g_mix(off, sel ? T->sel_text : T->accent, on), sel ? 0 : on * 5 / 16);
	pill(x + 12 * on / 16, y, 0, 5 * 16, g_mix(sel ? g_mix(T->sel, T->sel_text, 9) : T->dim, sel ? T->sel : knob, on), 0);
}

/* a time or a number in the figures of the Clock, but smaller and in any colour; x in 16ths of a pixel, returns the pixel where it ends */
static int small(int x, int y, int u, const char *s, uint16_t c, int shine)
{
	for (; *s; x += u * ADVANCE(*s) >> 4, s++)
		sign(*s == ':' ? COLON : *s - '0', x, y * 16, u, 8 + u / 10, c, shine);
	return x >> 4;
}

/* the day at this place of a row of seven, 0 is Monday: for some a week begins with Sunday */
static SMALL int weekday(int place) { return (place + WEEK_BEGINS) % 7; }

/* seven dots: the days on which it rings are lit */
static void dots(int x, int y, const struct wake *a, uint16_t c, uint16_t none)
{
	for (int i = 0; i < 7; i++) {
		int lit_day = a->days >> weekday(i) & 1;
		pill(x + i * 6, y, 0, lit_day ? 34 : 18, lit_day ? c : none, 0);
	}
}

/* the last row: a plus, and what it makes */
static void row_of_a_new_one(int y, int sel)
{
	uint16_t c = sel ? ON_GLASS : T->text, plus = sel ? c : T->accent;
	struct line upright = { 22 * 16, (y + 14) * 16, 0, 0, 0, 160, 0, 160 };
	pill(17, y + 19, 10, 18, plus, 0);
	draw(&upright, 1, y + 12, 14, 18, plus, 0);
	int runs = ui_text(&f_body, 32, y + 12, 90, "New alarm", c, sel);
	if (sel)
		ui_runs = runs ? y + 8 : 0;
}

/* today or tomorrow, and where the name has no room beside that, the short day: the name is whole then, as "Memo 10" has to be */
static const char *day_beside(char *s, const struct wake *a, const char *name)
{
	const char *on = which_day(a);
	int room = 105 - g_width(&f_body, tr(name));
	day_word(s, next_of(a, now), SHORT);
	return g_width(&f_body, tr(on)) > room && g_width(&f_body, s) <= room ? s : on;
}

/* below its time: the days on which it rings, and what sounds; or until when it was put off. c: as the time, d: as what matters less */
static void about_it(const struct wake *a, int y, int sel, uint16_t c, uint16_t d, uint16_t no_day)
{
	char s[TR_ROOM], u[TR_ROOM];
	const char *name = its_name(a);
	int x = 11;
	if (a->later) {
		clock_full(u, (int)(table.nap % DAY_MIN));
		tr_put(s, "Until _", u);
		name = s;
		d = c;
	} else if (missing(a)) { /* that is more important than the days */
		d = c;
	} else if (a->days) {
		dots(13, y + 29, a, a->on ? c : T->dim, no_day);
		x = 54;
	} else if (a->on && now) {
		x = g_text(&f_body, 11, y + 22, day_beside(u, a, name), c) + 5;
	}
	int runs = ui_text(&f_body, x, y + 22, 121 - x, name, d, sel);
	if (sel)
		ui_runs = runs ? y + 20 : 0; /* the shell moves it on */
}

static void row_of(const struct wake *a, int y, int sel)
{
	char s[TR_ROOM];
	int bright = sel && GLASS > 99; /* a surface, on which signs are dark */
	uint16_t half = g_mix(bright ? T->sel : T->dim, ON_GLASS, 10), d = sel ? half : T->dim, c = !a->on ? d : sel ? ON_GLASS : T->text;
	clock_str(s, a->at);
	int x = small(176, y + 5, 64, s, c, a->on && !sel ? 5 : 0);
	if (set.clock & CLOCK_12H)
		g_text(&f_body, x + 2, y + 8, a->at < 720 ? "am" : "pm", c);
	lever(101, y + 13, a->on ? 16 - sel * glides : sel * glides, bright);
	about_it(a, y, sel, c, d, g_mix(bright ? T->sel : T->bg2, T->dim, 8));
}

static void scene_list(void)
{
	char s[TR_ROOM];
	title(!now && table.n ? "Set the clock" : told_t && w ? until(s, next_of(w, now)) : "Alarms");
	if (!table.n) { /* as on the page of the Clock that leads here: nothing moves */
		sign(SIGNS + 1, 40 * 16, 22 * 16, 384, 16, T->dim, 0);
		ui_center(94, &f_bold, now ? "No alarm" : "What time is it?", T->text);
		one_button(now ? "New alarm" : "Set the clock");
		return;
	}
	ui_ways = 1;
	for (int i = top; i <= table.n && i < top + IN_SIGHT; i++) {
		int y = 21 + (i - top) * TALL;
		if (!g_hit(y - GLOW, TALL + 2 * GLOW))
			continue;
		if (i == row)
			ui_light(3, y, 122, TALL - 1);
		if (i == table.n)
			row_of_a_new_one(y, i == row);
		else
			row_of(&table.a[i], y, i == row);
	}
	if (row == table.n)
		one_button("New alarm");
	else {
		ui_button(3, KEY_Y, &k_play, table.a[row].on ? "Off" : "On");
		ui_button(-5, KEY_Y, &k_next, "Edit");
	}
	if (table.n >= IN_SIGHT)
		scroll_bar(top, IN_SIGHT, table.n + 1);
}

static void arrows(int x, int y0, int y1)
{
	ui_ways = 2;
	for (int i = 0; i < 4; i++) {
		g_rect(x - i, y0 + i, 2 * i + 1, 1, T->accent);
		g_rect(x - i, y1 - i, 2 * i + 1, 1, T->accent);
	}
}

static const char *seconds(char *s, uint32_t n)
{
	if (!n)
		return "Off";
	tr_num(s, n < 60 ? "_ s" : "_ min", n < 60 ? n : n / 60);
	return s;
}

/* what this row of the page is called, and says */
static void item_row(int i, int y, int sel)
{
	static const struct { const struct icon *sign; const char *name; } rows[] = {
		{ &s_note, 0 }, { &s_shuffle, "New daily" }, { &s_vol, "Volume" }, { &s_sun, "Fade in" }, { &s_clock, "Snooze" }, { &s_undo, "Skip next" },
		{ &s_bin, "Delete" } };
	char s[TR_ROOM];
	const char *meta = s, *name = rows[i - A_SOUND].name;
	*s = 0;
	switch (i) {
	case A_SOUND: name = its_name(w); break;
	case A_EACH:  meta = w->each ? "On" : "Off"; break;
	case A_VOL:   num_str(s, w->vol); break;
	case A_RISE:  meta = seconds(s, RISE(w)); break;
	case A_REST:  tr_num(s, "_ min", w->rest); break;
	case A_SKIP:  meta = w->day >= now / DAY_MIN ? "On" : "Off"; break;
	}
	if (sel)
		ui_mark(y);
	ui_row(y, rows[i - A_SOUND].sign, name, meta, sel);
}

/* the row `i` leads to, with the ones that say nothing now left out */
static int there_is(int i) { return i == A_SKIP ? w->days && w->on : i != A_EACH || w->song; }

/* the seven days, with a light below each on which it rings */
static void week(void)
{
	char s[TR_ROOM];
	if (!g_hit(63 - GLOW, 22 + 2 * GLOW))
		return;
	for (int i = 0; i < 7; i++) {
		int d = weekday(i), x = 10 + i * 18, rings = w->days >> d & 1, here = item == A_DAYS && d == day;
		if (here)
			ui_light(x - 8, 63, 17, 22);
		put_initial(s, d);
		text(x, 63, s, here ? T->sel_text : rings ? T->text : T->dim, 1);
		pill(x, 81, 0, rings ? 42 : 20, here ? T->sel_text : rings ? T->accent : T->dim, rings && !here ? 4 : 0);
	}
}

static void scene_one(void)
{
	char s[TR_ROOM];
	int on = w->on;
	title(!now ? "Set the clock" : item == A_DAYS && !w->days && on ? which_day(w) : until(s, next_of(w, now)));
	if (item == A_TIME && !field)
		ui_light(3, 20, 122, 41);
	time_big(w->at, 40, 29, field ? field : item == A_TIME ? IN_LIGHT : on ? 0 : NONE_LIT);
	if (field)
		arrows(lit, 19, 62);
	week();
	for (int i = first_item, y = 88; i < ITEMS && y < 140; i++)
		if (there_is(i))
			item_row(i, y, i == item && !field), y += ROW_H;
}

static void scene_sound(void)
{
	title("Sound");
	for (int i = 0; i < ROWS && first_sound + i <= TUNES; i++) {
		int n = first_sound + i, y = ROW_Y0 + i * ROW_H, sel = n == sound;
		if (sel)
			ui_mark(y);
		ui_row(y, n == SONGS ? &s_folder : !w->song && n == TUNE(w) + 1 ? &s_check : &s_note, n == SONGS ? "Songs" : tune_names[n - 1], "", sel);
	}
	scroll_bar(first_sound, ROWS, TUNES + 1);
}

/* How loud: a dial of as many strokes as the player's volume has steps. Below it is what is heard, and the light of the strokes goes with that. */
static void scene_dial(void)
{
	char s[128];
	const char *name = page == HEAR ? s : its_name(w);
	g_grad(T->bg, T->bg2);
	ui_status(page == HEAR ? "Alarm sound" : "Volume", T->dim);
	for (int i = 1; i <= VOLMAX; i++) {
		int at = 40960 + (i - 1) * 49152 / (VOLMAX - 1), on = i <= w->vol, from = 40 * 16, n = (on ? 10 : 7) * 16;
		int x = 64 * 16 + right(from, at), y = 74 * 16 + down(from, at), bx = right(n, at), by = down(n, at);
		struct line l = { x, y, 0, 0, bx, by, 0, n };
		draw(&l, 1, (y + (by < 0 ? by : 0)) >> 4, (__builtin_abs(by) >> 4) + 1, on ? 18 : 12,
			on ? g_mix(T->accent, T->glow, i * 16 / VOLMAX) : g_mix(T->bg2, T->dim, 8), on ? 2 + GLOW_NOW : 0);
	}
	num_str(s, w->vol);
	small(w->vol < 10 ? 904 : 743, 59, 120, s, T->text, 5);
	arrows(64, 51, 97);
	if (w->vol == VOLMAX)
		text(64, 99, "Full", T->text, 1);
	pretty_name(s, sizeof(s), file_name);
	int n = g_width(&f_bold, tr(name)), whole = n <= LCD_W - 8;
	ui_runs = ui_text(&f_bold, whole ? 64 - n / 2 : 8, 119, whole ? n : 112, name, T->text, 1) ? 117 : 0; /* the shell moves it on, between 8 and 120 */
	if (page == HEAR) {
		FIT_BOTH(&f_body, "Others", "Use it", 78);
		ui_button(3, KEY_Y, &k_back, "Others");
		ui_button(-3, KEY_Y, &k_play, "Use it");
	} else {
		one_button("OK");
	}
}

static void scene(void)
{
	if (page == LIST)
		scene_list();
	else if (page == ONE)
		scene_one();
	else if (page == SOUND)
		scene_sound();
	else
		scene_dial();
}

/* ---------- keys ---------- */

static int up_or_down(int k) { return k == KEY_MENU || k == KEY_DOWN; }
static int step(int from, int k, int n) { return (from + (k == KEY_MENU ? n - 1 : 1)) % n; }

/* the first of `high` rows in sight, so that the chosen one is among them */
static int in_sight(int first, int chosen, int high) { return chosen < first ? chosen : chosen >= first + high ? chosen - high + 1 : first; }

static void touch(void)
{
	changed = 1;
	w->on = 1;
	w->later = 0;
	once(w, now);
}

static void show(int p)
{
	page = p;
	ui_scroll = field = 0;
	if (p == LIST) {
		in_order();
		row = (int)(w - table.a);
		top = in_sight(top, row, IN_SIGHT);
	}
	hear(p == HEAR || (p == VOLUME && its_song(w)) ? A_SONG : p == VOLUME || (p == SOUND && sound != SONGS) ? A_TUNE : NOTHING);
}

static void open_one(int i)
{
	row = i;
	w = &table.a[i];
	item = field = 0;
	first_item = A_SOUND;
	show(ONE);
}

static void one_more(void)
{
	table.a[table.n] = usual;
	once(&table.a[table.n], now);
	open_one(table.n++);
	field = 1;
	changed = 1;
}

static void key_list(int k)
{
	if (up_or_down(k)) {
		row = step(row, k, table.n + 1);
		told_t = glides = 0;
	} else if (row == table.n) {
		if (!now)
			app_next = NEXT_APPS(APP_CLOCK, APP_ALARMS), app_busy = APP_OVER;
		else if (table.n < MOST)
			one_more();
		else
			app_say("No more alarms");
	} else if (k == KEY_NEXT) {
		open_one(row);
	} else {
		w = &table.a[row];
		int on = !w->on;
		touch();
		w->on = (uint8_t)on;
		glides = 16;
		told_t = glide_t = t_now;
	}
	top = in_sight(top, row, IN_SIGHT);
}

/* To the first day on which it could ring and that is not chosen yet: where Play is pressed once too often that adds a day, which is tomorrow for a
 * new one. If all are chosen it is the last one from now on */
static void to_days(void)
{
	item = A_DAYS;
	day = (int)(FIRST_DAY(w, now) % 7);
	for (int n = 0; n < 6 && w->days >> day & 1; n++)
		day = (day + 1) % 7;
}

/* the hours, and then the minutes */
static void key_time(int k)
{
	static int runs;
	if (up_or_down(k)) {
		int more = k == KEY_MENU, unit = field == 1 ? 60 : 1, most = field == 1 ? 24 : 60, v = w->at / unit % most, n = more ? v + 1 : v - 1;
		runs = t_now - key_t < 150 ? runs + 1 : 0; /* it is held: soon in steps of five minutes */
		if (runs > 9 && unit == 1)
			n = (v / 5 + (more ? 1 : v % 5 ? 0 : -1)) * 5;
		w->at = (uint16_t)(w->at + ((n + most) % most - v) * unit);
		touch();
	} else if (k == KEY_PREV) {
		field--;
	} else if (++field > 2) {
		field = 0;
		to_days();
	}
}

static void choose_item(int k)
{
	do
		item = step(item, k, ITEMS);
	while (!there_is(item));
	if (item == A_DAYS)
		to_days();
	if (item < first_item)
		first_item = item < A_SOUND ? A_SOUND : item;
	while (item > first_item + 2 + (first_item < A_SKIP && item > A_SKIP && !there_is(A_SKIP)))
		first_item++;
}

/* Play on a row of the page, or Prev and Next where they change something */
static void key_item(int k)
{
	static char about[16];
	switch (item) {
	case A_TIME:
		field = 1;
		return;
	case A_DAYS:
		if (k == KEY_PLAY)
			w->days ^= (uint8_t)(1 << day), touch();
		else
			day = (day + (k == KEY_NEXT ? 1 : 6)) % 7;
		return;
	case A_SOUND:
		sound = w->song ? SONGS : TUNE(w) + 1;
		first_sound = in_sight(0, sound, ROWS);
		show(SOUND);
		return;
	case A_VOL:
		show(VOLUME);
		return;
	case A_DELETE:
		clock_full(about, w->at);
		app_ask(&i_bell, about, 0, 0);
		return;
	case A_EACH:
		w->each = !w->each;
		name_song(w);
		break;
	case A_RISE:
		w->rise = next_value(RISE_OF(w), sizeof(rises));
		break;
	case A_REST:
		w->rest = (uint8_t)(3 + next_value(w->rest - 3, 18));
		break;
	case A_SKIP:
		w->day = (uint16_t)(w->day >= now / DAY_MIN ? 0 : next_of(w, now) / DAY_MIN);
		w->on = 1;
		break;
	}
	changed = 1;
}

static void key_one(int k)
{
	if (field)
		key_time(k);
	else if (up_or_down(k))
		choose_item(k);
	else
		key_item(k);
}

/* Music shows its folders, and what is chosen there comes back to here. again: the one that was on show */
static void others(int again)
{
	table.open = (uint8_t)(w - table.a + 1);
	changed = 1;
	hear(NOTHING);
	song_wanted = again ? 2 : 1;
	if (!again)
		app_say("Choose a song");
	if (playing) /* or it could not be chosen itself: its row would show it */
		app_song(0), cut_song = 1;
	app_next = NEXT_MUSIC;
	leaves = 1;
}

static void key_sound(int k)
{
	if (up_or_down(k)) {
		sound = step(sound, k, TUNES + 1);
		show(SOUND);
	} else if (sound != SONGS) {
		w->tune = (uint8_t)(sound - 1);
		w->song = w->lost = 0;
		changed = 1;
		show(ONE);
	} else {
		others(0);
	}
	first_sound = in_sight(first_sound, sound, ROWS);
}

static void key_dial(int k)
{
	int v = w->vol + (k == KEY_MENU ? 1 : -1);
	if (up_or_down(k)) {
		if (v > 0 && v <= VOLMAX)
			w->vol = (uint8_t)v, changed = 1;
	} else if (page == VOLUME) {
		show(ONE);
	} else if (heard) {
		take(0);
		show(ONE);
	} else {
		app_say("Can't play file");
	}
}

static void delete_it(void)
{
	int i = (int)(w - table.a);
	memmove(w, w + 1, (size_t)(--table.n - i) * sizeof(*w));
	w -= i && i == table.n;
	changed = 1;
	show(LIST);
}

static int key(int k)
{
	int steps = page == ONE && (field || item == A_DAYS || item == A_RISE || item == A_REST); /* there Prev is for the value before, and not for back */
	if (k == KEY_YES) {
		delete_it();
	} else if (k != KEY_BACK && (k != KEY_PREV || steps)) {
		if (page == LIST)
			key_list(k);
		else if (page == ONE)
			key_one(k);
		else if (page == SOUND)
			key_sound(k);
		else
			key_dial(k);
	} else if (page == LIST) {
		return 0;
	} else if (page == HEAR) {
		others(1);
	} else {
		show(page == ONE ? LIST : ONE);
		told_t = page == LIST ? t_now : 0;
	}
	key_t = t_now;
	app_draw(0, LCD_H);
	return 1;
}

static void look(void)
{
	now = clock_now() < 0 ? 0 : moment();
}

/* A second after the last key it is written. Where music plays that would be heard, and has time: only the clock has to know it now */
static void save_soon(void)
{
	if (!changed || t_now - key_t <= 1000)
		return;
	if (!playing || !save_later()) {
		save();
	} else if (changed == 1) {
		changed = 2;
		alarms_next();
	}
}

static void tick(void)
{
	uint32_t was = now;
	int glow = GLOW_NOW;
	t_now = clock_ms();
	look();
	hear_tick();
	if (leaves && !plays && !aside.there && chime_n < 0) {
		save();
		app_busy = APP_OVER;
		return;
	}
	save_soon();
	if (page >= VOLUME && glow != GLOW_NOW)
		app_draw(HDR_H, 98);
	if (glides && t_now - glide_t > 12) {
		glides = 16 - (int)(t_now - glide_t) / 10;
		glides = glides < 0 ? 0 : glides;
		app_draw(21 + (row - top) * TALL, TALL);
	}
	if (told_t && t_now - told_t > 2000)
		told_t = 0, app_draw(0, HDR_H);
	if (was != now)
		app_draw(0, LCD_H);
}

/* the next one is chosen when the list opens, also if that is one that was put off */
static int comes(const struct wake *a) { return table.next != NEVER && rings_after(a, now) == table.next; }

/* from the menu of the song that plays: that wakes with a new one */
static void open_new(void)
{
	song_is(play_dir, play_name);
	one_more();
	take(player_total_secs > 900 ? player_secs : 0);
}

/* from Music, where a song was to be chosen for this one */
static void open_again(int i, int how)
{
	open_one(i);
	item = A_SOUND;
	if (how != SONG_CHOSEN)
		return;
	song_is(req_dir, req_name);
	show(HEAR);
}

static void open_list(void)
{
	while (row < table.n - 1 && !comes(&table.a[row]))
		row++;
	row = comes(&table.a[row]) ? row : 0;
	top = in_sight(0, row, IN_SIGHT);
}

static int open(void)
{
	int how = song_wanted, one;
	song_wanted = 0;
	if (!words())
		return 0;
	opened = 1;
	paper = on_paper();
	look();
	w = table.a;
	if (!table_now())
		take_over();
	else
		agree(looked());
	for (int i = 0; i < table.n; i++)
		name_song(&table.a[i]);
	one = table.open;
	table.open = 0;
	first_item = A_SOUND;
	t_now = key_t = clock_ms();
	if (app_row.back && table.n < MOST) {
		open_new();
	} else if (one && one <= table.n && how) {
		open_again(one - 1, how);
	} else {
		open_list();
		if (app_row.back)
			app_say("No more alarms");
	}
	return 1;
}

static void leave(void)
{
	hear(NOTHING); /* its notes are here, and will be gone */
	if (aside.there) {
		ringing &= (uint8_t)~THEN_SOUND; /* it was only to be tried */
		done();
	}
	in_order();
	save();
}

/* Only the registers know one, and it is still to come. So nothing is written: how often that one was put off, and the like, is nowhere else */
static int stays(uint32_t is, uint32_t was)
{
	if (table.mark || changed || !table.n || was <= is)
		return 0;
	alarm_arm();
	if (was == is + 1) /* that minute has begun */
		ticking.state |= ALARM_CAME;
	return 1;
}

/* The player calls it at each start, too, without opening it: then nobody sees it, and the next alarm is worked out anew. What should have rung while
 * the player was off, and could not, is told; but within some minutes it still rings. So does ring_alone() (shell/programs.c), when what rings cannot be read: then
 * the one that has come is over, and the signal there gets as loud as that was to be. */
static void work_out(void)
{
	if (!table_now())
		take_over();
	uint32_t is = moment(), file = table.next, was = registered(file), from = looked();
	int fails = ringing && (ticking.state & ALARM_CAME);
	if (clock_now() < 0) {
		alarm_arm();
		return;
	}
	if (ringing)
		audio_volume(for_ears(level(fails ? loudness_of(REG(CLOCK_ALARM), REG(CLOCK_BITS)) : usual.vol, 0, 0)));
	if (!fails && was <= is && was >= is - 10 && (REG(CLOCK_CTL) & 2)) { /* it was ringing, and nobody has answered yet: it goes on */
		ticking.state |= ALARM_CAME;
		return;
	}
	if (!fails && stays(is, was))
		return;
	if (fails)
		from = was;
	else if (was < is)
		table.missed = was, from = is - 11;
	if (table.missed)
		ticking.state |= ALARM_MISSED;
	agree(from);
	if (changed || (table.mark && (moved || table.next != file))) {
		table.mark = TABLE;
		table_save();
	}
}

static void close(void)
{
	if (opened)
		leave();
	else if (words())
		work_out();
}

APP_HEAD app_alarms = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 0 };
