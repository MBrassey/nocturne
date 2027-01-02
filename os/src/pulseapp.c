/* Pulse: a synthesizer in More. Up to four shapes lie one in the other and turn once in a bar. Whenever a corner passes the top, the shape's voice
 * sounds: 3 against 4 against 5, to be heard and to be seen. See app.h. The picture is shapes.c, the instrument synth.c, a minute of it as a file
 * minute.c; all about it: docs/dev/pulse.md.
 *
 * All that can be chosen lies one below the other, as M and VOL go: the shapes from the outermost to the innermost, the pattern, and on a second
 * page what the shape sounds like, and the tempo and the scale of all. Next and Previous change it: a corner more or less, another pattern, another
 * value. Play starts and stops, but on the last two rows it does what they say. Shaking the player makes a new pattern, tilting it opens and
 * closes a filter.
 *
 * Eight buttons are enough for it, as nothing has a mode. Whatever is changed in a pattern that came along becomes one of the listener's own at once. */
#include <string.h>
#include "app.h"
#include "audio.h"
#include "bt.h"
#include "codec.h"
#include "guard.h"
#include "hw.h"
#include "keys.h"
#include "lcd.h"
#include "library.h"
#include "load.h"
#include "player.h"
#include "settings.h"
#include "steps.h"
#include "tilt.h"
#include "wires.h"
#include "eq.h"
#include "fs.h"
#include "ui.h"
#include "patterns.h"
#include "shapes.h"
#include "minute.h"
#include "nand.h"

#ifdef SIM
#define STACK_ENOUGH() 1
#else
extern uint8_t __stack_bottom[];
#define STACK_ENOUGH() ((int)((uint8_t *)__builtin_frame_address(0) - __stack_bottom) > TONE_STACK + 1500)
#endif

/* ---------- what is chosen, and what is kept ---------- */

#define OWN 10
static const char own_name[OWN][8] = { "Rigel", "Mira", "Deneb", "Altair", "Spica", "Antares", "Sirius", "Castor", "Capella", "Atria" };
#define MARK 0x31534c50u /* another one when struct kept changes */
static struct kept {
	uint32_t mark, news;       /* the higher news is the later one */
	uint16_t have;             /* which of the listener's own there are, a bit each */
	uint8_t number, sel, who;  /* the pattern, 0.. or PATTERNS + an own one; what is chosen; the shape chosen last */
	uint8_t none[3];
	struct pattern own[OWN];
	uint32_t sum;
} kept;
static struct pattern now; /* what sounds */
static uint32_t save_at;   /* it is to be written then, 0 = nothing new */
static int surprised;      /* the own pattern that shaking made, + 1, and nobody has changed since */

/* How many there are of each: what a shape has, one byte after the other as in struct shape, and then the tempos and the moods */
static const uint8_t most[] = { MOST_CORNERS + 1, VOICES, TUNES, HEIGHTS, LOUDS + 1, ECHOES, TEMPOS_MOST + 1, MOODS };
_Static_assert(sizeof(struct shape) == 6, "most[]");

enum { ON_PATTERN = SHAPES, ON_VOICE, ON_TUNE, ON_HEIGHT, ON_LOUD, ON_ECHO, ON_TEMPO, ON_MOOD, ON_VOLUME, ON_TAPE, ON_DELETE, ALL };
static int first_row; /* the first of the second page that is on show */

static int mine(void) { return kept.number >= PATTERNS; }

static const char *name_of(int i) { return i < (int)PATTERNS ? patterns[i].name : own_name[i - PATTERNS]; }

static int here(int i) { return i < (int)PATTERNS || kept.have >> (i - PATTERNS) & 1; }

static uint32_t sum_of(const struct kept *k) { return sum_until(k, sizeof(*k) - 4); }

/* The first place for an own pattern that is free; there are OWN, and nothing makes way for a new one by itself */
static int free_place(int taken)
{
	int i = 0;
	while (i < OWN && taken >> i & 1)
		i++;
	return i;
}

static void none_free(void) { app_say("Delete one first"); } /* drawn at once: over what lies in the strip */

#define PULSE_FILE "/A02OS.PUL" /* two copies of struct kept, 512 bytes apart: one is always whole */

static uint32_t filed; /* the listener's own patterns as the file has them: */
static uint32_t owned(void) { return kept.have ? sum_until(kept.own, sizeof(kept.own)) ^ kept.have : 0; }

/* The sums of two copies: the last one in the file that these here have all of, and the one that was written last, even if that went wrong */
static uint32_t known, tried;
static uint16_t waits;        /* those of the first one that have no place here yet, a bit each */

/* The later one of the two copies at `path`, in the strip. 0 = there is none, or it cannot be read now */
static struct kept *copy_at(const char *path)
{
	FIL f;
	UINT n;
	struct kept *k = (struct kept *)(void *)strip, *is = 0;
	if (!path || f_open(&f, path, FA_READ) != FR_OK)
		return 0;
	for (int i = 0; i < 2; i++, k++)
		if (!f_lseek(&f, (FSIZE_t)i * 512) && !f_read(&f, k, sizeof(*k), &n) && n == sizeof(*k) && k->mark == MARK && k->sum == sum_of(k)
				&& (!is || (int32_t)(k->news - is->news) >= 0) && k->number < PATTERNS + OWN && k->sel < ALL && k->who < SHAPES)
			is = k;
	f_close(&f);
	for (int i = 0; is && i < OWN * SHAPES; i++) {
		struct shape *s = &is->own[i / SHAPES].shape[i % SHAPES];
		for (unsigned k = 0; k < sizeof(*s); k++)
			if (((const uint8_t *)s)[k] >= most[k])
				*s = patterns[0].is.shape[i % SHAPES];
	}
	return is;
}

static void read_kept(void)
{
	const char *path = own_file(PULSE_FILE);
	const struct kept *is = copy_at(path);
	if (!is) /* a card has those of an earlier version, and the player its own while a card takes its place */
		is = copy_at(other_file(path));
	kept = (struct kept){ .mark = MARK, .sel = ON_PATTERN, .who = SHAPES - 1 };
	if (is)
		kept = *is;
	known = kept.sum;
	if (!here(kept.number))
		kept.number = 0;
	if (kept.sel > ON_PATTERN) /* it always opens with the shapes */
		kept.sel = (uint8_t)(SHAPES - 1 - kept.who);
	filed = owned();
}

/* Another card has come, or it can be read by now: the patterns in its file stay, too. One whose place is taken gets another. 0 = there are not enough */
static int join(const struct kept *is)
{
	if (is->sum != known && is->sum != tried) {
		known = is->sum;
		waits = is->have & ((1 << OWN) - 1);
	}
	for (int i = 0; i < OWN; i++) {
		int k = 0, to = i;
		if (!(waits >> i & 1))
			continue;
		while (k < OWN && !(kept.have >> k & 1 && !memcmp(&kept.own[k], &is->own[i], sizeof(kept.own[k]))))
			k++;
		if (k == OWN) { /* the same one is not here */
			if (kept.have >> i & 1 && (to = free_place(kept.have | waits)) == OWN)
				continue;
			kept.own[to] = is->own[i];
			kept.have |= (uint16_t)(1 << to);
		}
		waits &= (uint16_t)~(1 << i);
	}
	return !waits;
}

/* One that has come, or has gone: the shell only looks for that while no program is at work, and this one is as long as it sounds */
static void look_for_card(void)
{
	if (disk_card() != HAS(CARD) && card_start())
		app_say("Card ready");
}

static void write_kept(void)
{
	static uint8_t told;
	FIL f;
	UINT n;
	uint32_t t = clock_ms();
	const char *path = own_file(PULSE_FILE);
	save_at = 0;
	if (!path || store_of(path) == CARD) {
		look_for_card();
		path = own_file(PULSE_FILE);
	}
	if (!path || !can_write(store_of(path))) {
		if (owned() == filed) /* nothing would be lost */
			return;
		if (!told)
			app_say(no_save(path));
		told = 1;
		/* Perhaps one is put in now. A worn one may take a second each time, and no button is seen meanwhile */
		save_at = clock_ms() + 3000 + (clock_ms() - t) * 8;
		return;
	}
	const struct kept *is = copy_at(path);
	if (is && !join(is)) {
		none_free();
		return;
	}
	if (is) /* this one stays until the new one is written */
		kept.news = is->news;
	kept.news++;
	kept.sum = tried = sum_of(&kept);
	if (f_open(&f, path, FA_OPEN_ALWAYS | FA_WRITE) != FR_OK) {
		app_say(no_save(path));
		return;
	}
	FRESULT r = f_lseek(&f, (FSIZE_t)(kept.news & 1) * 512);
	if (!r)
		r = write_well(&f, &kept, sizeof(kept), &n);
	if (r | f_close(&f))
		app_say(no_save(path));
	else
		known = tried, filed = owned(), told = 0;
}

static uint8_t line_new; /* the last line has to be drawn anew */
static void changed(void)
{
	line_new = 1;
	save_at = clock_ms() + 1500; /* after a moment of quiet */
}

/* The pattern is changed: one that came along stays as it is, and what comes of it is an own one */
static void edit(void)
{
	int i = mine() ? kept.number - (int)PATTERNS : free_place(kept.have);
	if (i < OWN) {
		kept.have |= (uint16_t)(1 << i);
		kept.own[i] = now;
		kept.number = (uint8_t)(PATTERNS + i);
	} else {
		none_free();
		now = patterns[kept.number].is;
	}
	surprised = 0;
	synth_play(&now);
	changed();
}

/* ---------- sound ---------- */

#define PART 512
#define PIECES 6 /* so many lie in shared_buf, before the hall (synth.c) */
_Static_assert(PART * 4 * PIECES <= SHARED_BUF - 6144, "pieces");
static struct { uint64_t at; uint32_t step; } begins[PIECES]; /* the bar, and where in it (32 bits), at the first sample of each */
static struct { uint64_t at; uint32_t step, since; const uint8_t *p; } heard;
static uint64_t made;
static uint8_t filled, waiting, sounds, resume; /* so many pieces wait; sounds: the output runs */
static uint32_t struck_t[SHAPES];

static int16_t *piece(int i) { return (int16_t *)(void *)(shared_buf + i * PART * 4); }

/* Run by everything that waits. Adds to the queue only while there is room, so that it never waits itself. */
static void pump(void)
{
	static uint8_t within;
	if (within || !sounds || !STACK_ENOUGH())
		return;
	within = 1;
	if (bt_state == BT_CONNECTED) /* they may have come in the middle of a picture, before tick() has seen it: from now on it is all for them */
		guard_quiet();
	for (;;) {
		uint32_t n, in = 0;
		const uint8_t *p = audio_playing(&n);
		int i = 0;
		while (i < PIECES && (in = (uint32_t)(p - (uint8_t *)piece(i))) >= PART * 4)
			i++;
		int waits = i < PIECES ? (filled - i + PIECES) % PIECES : 0;
		waiting = (uint8_t)waits;
		if (p != heard.p) {
			heard.p = p;
			heard.since = clock_ms();
			if (waits)
				heard.at = begins[i].at + (uint64_t)begins[i].step * (in / 4), heard.step = begins[i].step;
			else
				heard.at = made, heard.step = synth.runs ? synth.step : 0;
		}
		if (waits > AUDIO_BUFS - 3)
			break;
		int16_t *to = piece(filled);
		stopwatch(DECODING);
		synth_piece(to, PART);
		tone(to, PART, 2, SYNTH_HZ);
		stopwatch(DECODING);
		uint64_t end = (uint64_t)synth.bar << 32 | synth.at;
		uint32_t step = synth.runs ? synth.step : 0;
		begins[filled].at = end - (uint64_t)step * (PART - 1); /* the last sample made is the one that at stands for */
		begins[filled].step = step;
		made = end + step;
		filled = (uint8_t)((filled + 1) % PIECES);
		audio_queue(to, PART * 4);
	}
	within = 0;
}

#define BT_LATE 180 /* so many ms the sound takes to the ear, by Bluetooth */

/* The bar, and where in it, that is to be heard now */
static uint64_t hears(void)
{
	if (!sounds)
		return made;
	uint64_t each = (uint64_t)heard.step * SYNTH_HZ / 1000, t = heard.at + each * (clock_ms() - heard.since);
	t = t < made ? t : made;
	uint64_t late = bt_state == BT_CONNECTED ? each * BT_LATE : 0;
	return t > late ? t - late : 0;
}

static void silence(void)
{
	sounds = 0;
	synth.runs = 0;
	audio_drop();
	guard_quiet();
}

static int sound(int asked) /* asked: a button was pressed for it. Else it only goes on, if it may */
{
	if (sounds)
		return 1;
	if (asked && !app_play(1))
		return 0;
	guard_settle();
	app_awake();
	audio_start(SYNTH_HZ, 0);
	heard.p = 0;
	filled = 0;
	sounds = 1;
	return 1;
}

static void start(int asked)
{
	if (!sound(asked))
		return;
	synth_start();
	made = (uint64_t)synth.bar << 32 | synth.at;
	pump();
}

static void strike(int s)
{
	if (!synth.runs && !guard_must_pause() && sound(1)) { /* once headphones have been pulled out, only Play lets the speaker sound */
		synth_strike(s);
		pump();
	}
	struck_t[s] = clock_ms();
}

/* ---------- the pattern ---------- */

static void choose(int i)
{
	kept.number = (uint8_t)i;
	now = mine() ? kept.own[i - PATTERNS] : patterns[i].is;
	synth_play(&now);
	surprised = 0;
	changed();
}

static int chance(int n)
{
	synth.noise = synth.noise * 1664525u + 1013904223u;
	return (int)((synth.noise >> 16) * (uint32_t)n >> 16);
}

/* A new one, and one that sounds well: low voices inside, and the outer ones high and further away */
static void surprise(void)
{
	static const uint8_t role[SHAPES][4] = { { V_KICK, V_BASS, V_KICK, V_PAD }, { V_BASS, V_KEYS, V_STRING, V_BASS }, { V_PLUCK, V_KEYS, V_STRING, V_WOOD },
		{ V_BELL, V_GLASS, V_HAT, V_DROP } };
	static const uint8_t loud[VOICES] = { 5, 4, 4, 4, 2, 5, 3, 4, 3, 1, 1, 4 };
	static const uint8_t few[] = { 1, 2, 2, 3, 4, 4 }, many[] = { 3, 4, 5, 5, 6, 7, 7, 8, 9 };
	int i = surprised ? surprised - 1 : free_place(kept.have);
	if (i == OWN) {
		none_free();
		return;
	}
	struct pattern *p = &kept.own[i];
	memset(p, 0, sizeof(*p));
	for (int s = 0; s < SHAPES; s++) {
		struct shape *is = &p->shape[s];
		is->voice = role[s][chance(4)];
		if (s && is->voice == p->shape[s - 1].voice)
			is->voice = role[s][3];
		is->corners = s ? many[chance(sizeof(many))] : few[chance(sizeof(few))];
		for (int k = 0; k < s; k++)
			if (p->shape[k].corners == is->corners)
				is->corners = (uint8_t)(is->corners % 9 + 1);
		is->tune = (uint8_t)(s ? 1 + chance(TUNES - 1) : 0);
		is->height = (uint8_t)(s == 3 && chance(3) == 0 ? 2 : 1);
		is->loud = loud[is->voice];
		is->echo = (uint8_t)(is->voice == V_KICK || is->voice == V_BASS ? 0 : s + chance(2));
	}
	p->mood = (uint8_t)chance(MOODS);
	p->tempo = (uint8_t)(3 + chance(14));
	kept.have |= (uint16_t)(1 << i);
	choose((int)PATTERNS + i);
	surprised = i + 1;
	if (kept.sel > ON_PATTERN)
		app_draw(0, LCD_H);
	for (int s = 0; s < SHAPES; s++)
		struck_t[s] = clock_ms();
	if (!synth.runs && !guard_must_pause())
		start(1);
}

/* ---------- the rows of the second page ---------- */

#define ROW_AT 22
#define ROW_TALL 17
#define IN_SIGHT 8 /* rows of the second page */
/* The volume is only there for a player without buttons for it. */
static int place(int row) { return row - ON_VOICE - (row > ON_VOLUME && have_vol()); }
static int rows_y(int row) { return ROW_AT + (place(row) - first_row) * ROW_TALL; }

/* ---------- a recording of it ---------- */

static uint8_t takes, plays; /* so wide is the light on its row, which grows from left to right, or 0; plays: it did before, and goes on afterwards */
static uint32_t room[SYNTH_ROOM];

static void anew(void)
{
	synth_open(room);
	synth.noise = cycles() | 1;
	synth_play(&now);
}

static void taken(const char *what) /* it is over */
{
	takes = 0;
	if (what)
		app_say(what);
	anew();
	resume = plays;
	app_draw(0, LCD_H);
}

static void take(void)
{
	plays = synth.runs;
	silence();
	anew();
	takes = 1;
	look_for_card();
	const char *why = minute_begins(name_of(kept.number));
	if (why)
		taken(why);
}

/* ---------- the motion sensor ---------- */

static uint32_t hint_at; /* then is said what nobody can guess: when the program is opened for the first time */

#define ONE_G 4096
static struct { int side, up, slow[3], rest, still; uint32_t at, shook; } hand; /* how the player is held: -256 to 256 to the side, and to the front */

static void feel(void)
{
	uint32_t t = clock_ms(), ms = t - hand.at;
	if (ms < 30)
		return;
	hand.at = t;
	if (pace.there != AWAKE || dark || keys_lock) { /* in a pocket it sounds as it is meant */
		synth.open = 0;
		return;
	}
	int change = 0;
	for (int i = 0; i < 3; i++) {
		int d = pace.raw[i] - hand.slow[i];
		change += d < 0 ? -d : d;
		hand.slow[i] += d / 4;
	}
	int right = tilt(pace.raw, 0) * 256 / ONE_G, front = tilt(pace.raw, 1) * 256 / ONE_G;
	if (change > ONE_G * 3 / 2 && !WALKING) { /* a shake: twice within half a second */
		if (t - hand.shook < 500 && t - hand.shook > 80) {
			hand.shook = t - 5000;
			surprise();
			return;
		}
		if (t - hand.shook > 500)
			hand.shook = t;
	}
	/* while the player lies somewhere, how it lies is what it rests at */
	hand.still = change < ONE_G / 40 ? hand.still + (int)ms : 0;
	if (hand.still > 3000)
		hand.rest += (right - hand.rest) / 16;
	int side = right - hand.rest;
	side = side > 256 ? 256 : side < -256 ? -256 : side;
	hand.side += (side - hand.side) / 4;
	hand.up += ((front > 256 ? 256 : front < -256 ? -256 : front) - hand.up) / 4;
	int away = hand.side < 0 ? -hand.side : hand.side;
	away = away < 52 ? 0 : (away - 52) * 256 / 150; /* 12 degrees do nothing, and from 52 on it is all */
	synth.open = (int16_t)((hand.side < 0 ? -1 : 1) * (away > 256 ? 256 : away));
}

/* ---------- the picture ---------- */

static void look_now(void)
{
	uint32_t ms = clock_ms();
	struct view v = { .is = &now, .turn = (uint32_t)hears(), .bar_ms = 4 * 60000u / (uint32_t)TEMPO(now.tempo), .side = hand.side, .up = hand.up,
		.chosen = kept.sel < SHAPES ? kept.who : NONE, .runs = synth.runs };
	for (int s = 0; s < SHAPES; s++)
		v.since[s] = ms - struck_t[s];
	shapes_look(&v);
}

/* The last line: how many corners each has, from the outermost to the innermost, and the pattern's name */
#define LINE_Y 139
static void last_line(void)
{
	if (!g_hit(LINE_Y - GLOW, LCD_H - LINE_Y + GLOW))
		return;
	for (int i = 0; i < SHAPES; i++) {
		int s = SHAPES - 1 - i, x = 5 + i * 15;
		char digit[2] = { (char)('0' + now.shape[s].corners), 0 };
		uint16_t c = kept.sel == i ? T->sel_text : now.shape[s].corners ? shape_colour(s) : T->dim;
		if (kept.sel == i)
			ui_light(x - 2, LINE_Y, 15, 17);
		g_text(&f_body, x + (11 - g_width(&f_body, digit)) / 2, LINE_Y + 2, digit, c);
	}
	int w = g_width(&f_body, name_of(kept.number)), x = 118 - w, chosen = kept.sel == ON_PATTERN;
	if (chosen)
		ui_light(x - 6, LINE_Y, w + 10, 17);
	g_text(&f_body, x, LINE_Y + 2, name_of(kept.number), chosen ? T->sel_text : T->text);
}

/* ---------- the second page ---------- */

static const char voice_name[VOICES][7] = { "Drum", "Snare", "Cymbal", "Wood", "Drop", "Bass", "Synth", "Guitar", "Piano", "Bell", "Glass", "Chord" };

static void dots_row(int x, int y, const int8_t *step, int n, uint16_t c)
{
	for (int i = 0; i < n; i++) {
		int h = 12 - step[i];
		g_rect(x + i * 6, y + (h < 0 ? 0 : h), 4, 2, c);
	}
}

/* What it is set to, at the right: a word, a number, or a little picture of it. c: the colour of words; off: of what is there, and is not meant */
static void row_value(int row, int y, uint16_t c, uint16_t dim, uint16_t off)
{
	const struct shape *is = &now.shape[kept.who];
	const struct tune *tune = &synth_tunes[is->tune];
	const struct mood *mood = &synth_moods[now.mood % MOODS];
	char number[12];
	const char *word = "";
	switch (row) {
	case ON_VOICE:
		word = voice_name[is->voice];
		break;
	case ON_TEMPO:
		num_str(number, (uint32_t)TEMPO(now.tempo));
		word = number;
		break;
	case ON_TUNE:
		dots_row(120 - 6 * tune->n, y + 1, tune->step, tune->n, dim);
		break;
	case ON_HEIGHT:
		for (int i = 0; i < HEIGHTS; i++)
			g_rect(100 + i * 6, y + 12 - i * 4, 4, 2, i == is->height ? c : off);
		break;
	case ON_LOUD:
		for (int i = 0; i < LOUDS; i++)
			g_rect(82 + i * 6, y + 13 - i * 2, 4, 1 + i * 2, i < is->loud ? c : off);
		break;
	case ON_ECHO:
		for (int i = 0; i < ECHOES; i++)
			g_rrect(86 + i * 7, y + 6, 5, 5, 2, i < is->echo ? c : off);
		break;
	case ON_MOOD: /* the keys of a piano */
		for (int i = 0; i < 12; i++) {
			int in = 0, black = 0x54a >> i & 1;
			for (int k = 0; k < 7; k++)
				in |= (mood->steps[k] + mood->key) % 12 == i;
			g_rect(70 + i * 4, y + (black ? 3 : 6), 3, black ? 5 : 7, in ? c : off);
		}
		break;
	}
	if (word[0])
		g_text(&f_body, 118 - g_width(&f_body, word), y + 2, word, c);
}

static void row_drawn(int row, int y)
{
	static const char *const label[] = { "Sound", "Melody", "Pitch", "Loudness", "Echo", "Tempo", "Scale", "Volume", "Record 1 minute", "Delete pattern" };
	int chosen = kept.sel == row;
	uint16_t c = chosen ? T->sel_text : T->text, dim = chosen ? T->sel_text : T->dim, off = g_mix(chosen ? T->sel : T->bg, dim, 5);
	if (chosen)
		ui_light(4, y, takes ? takes : 120, 17);
	g_text(&f_body, 10, y + 2, label[row - ON_VOICE], chosen && takes ? T->text : c);
	if (chosen && takes) { /* the part that lies in the light */
		g_clipx(0, takes);
		g_text(&f_body, 10, y + 2, label[row - ON_VOICE], c);
		g_clipx(0, LCD_W);
	}
	row_value(row, y, c, dim, off);
}

static void second_page(void)
{
	for (int row = ON_VOICE; row <= (mine() ? ON_DELETE : ON_TAPE); row++) {
		if ((row == ON_VOLUME && have_vol()) || place(row) < first_row || place(row) >= first_row + IN_SIGHT)
			continue;
		if (g_hit(rows_y(row) - GLOW, 17 + 2 * GLOW))
			row_drawn(row, rows_y(row));
	}
}

/* On the second page the shape that it is about stands before the pattern's name */
static void title(void)
{
	if (kept.sel <= ON_PATTERN) {
		ui_status("Pulse", T->dim);
		return;
	}
	char name[16] = "      ";
	strcpy(name + 6, name_of(kept.number));
	ui_status(name, T->dim);
	if (!ui_told()) /* else something is said there now */
		shapes_small(kept.who);
}

static void scene(void)
{
	shapes_ground();
	if (g_hit(0, HDR_H))
		title();
	if (kept.sel > ON_PATTERN) {
		second_page();
	} else {
		shapes_part();
		last_line();
	}
	ui_ways = 1;
}

/* ---------- the program ---------- */

static int open(void)
{
	codec_lend(); /* first: if it cannot be read, something else is there all the same */
	if (!load("NOCSYNTHCOD", codec_place, CODEC_PLACE))
		return 0;
	read_kept();
	shapes_start();
	now = mine() ? kept.own[kept.number - PATTERNS] : patterns[kept.number].is;
	anew();
	hand.at = clock_ms();
	if (!kept.news)
		hint_at = clock_ms() + 9000, changed();
	feed_also = pump;
	if (clock_ms() - hand_t < 2000) {
		guard_user_play();
		start(1);
	}
	return 1;
}

static void close(void)
{
	if (takes)
		minute_ends(0);
	sounds = 0;
	feed_also = 0;
	audio_drop();
	guard_off();
	if (save_at)
		write_kept();
	settings_save();
}

static uint8_t moved(uint8_t v, int by, int n, int round) /* round: after the last one comes the first */
{
	int to = v + by;
	return (uint8_t)(round ? (to + n) % n : to < 0 ? 0 : to > n - 1 ? n - 1 : to);
}

static int next_pattern(int i, int by)
{
	do
		i = (i + by + (int)PATTERNS + OWN) % ((int)PATTERNS + OWN);
	while (!here(i));
	return i;
}

/* The own one is gone: the one before it is chosen */
static void deleted(void)
{
	int i = kept.number - (int)PATTERNS;
	if (i >= 0)
		kept.have &= (uint16_t)~(1 << i);
	choose(next_pattern(kept.number, -1));
	kept.sel = ON_PATTERN;
	app_draw(0, LCD_H);
}

/* M and VOL: what is above it, or below. Only a pattern of the listener's own can be deleted */
static void walk(int by)
{
	int to = kept.sel, was = to > ON_PATTERN;
	do
		to += by;
	while (to == ON_VOLUME && have_vol());
	if (to < 0 || to >= (mine() ? ALL : ON_DELETE))
		return;
	kept.sel = (uint8_t)to;
	if (to < SHAPES)
		kept.who = (uint8_t)(SHAPES - 1 - to);
	first_row = to <= ON_PATTERN || place(to) < first_row ? 0 : place(to) - first_row >= IN_SIGHT ? place(to) - IN_SIGHT + 1 : first_row;
	app_draw(0, was != (to > ON_PATTERN) || to > ON_PATTERN ? LCD_H : 0);
	app_draw(LINE_Y - GLOW, LCD_H - LINE_Y + GLOW);
	changed();
}

/* Next and Previous on a shape: a corner more, or less */
static void corner(int by)
{
	struct shape *is = &now.shape[kept.who];
	uint8_t n = moved(is->corners, by, most[0], 0);
	if (n == is->corners)
		return;
	is->corners = n;
	edit();
	if (n)
		strike(kept.who);
}

/* ..on a row of the second page that is set to something */
static void value(int by)
{
	int row = kept.sel - ON_VOICE + 1, of_shape = kept.sel < ON_TEMPO;
	uint8_t *v = of_shape ? (uint8_t *)&now.shape[kept.who] + row : kept.sel == ON_TEMPO ? &now.tempo : &now.mood;
	*v = moved(*v, by, most[row], kept.sel == ON_VOICE || kept.sel == ON_TUNE || kept.sel == ON_MOOD);
	edit();
	if (of_shape)
		strike(kept.who);
	app_draw(0, LCD_H);
}

/* ..and on one that does something */
static void does(int by)
{
	if (kept.sel == ON_VOLUME)
		key_inject = by > 0 ? KEY_VOLUP : KEY_VOLDN;
	if (kept.sel == ON_TAPE && by > 0)
		take();
	if (kept.sel == ON_DELETE && by > 0)
		app_ask(&i_pulse, name_of(kept.number), 0, 0);
}

static void change(int by)
{
	if (kept.sel < SHAPES) {
		corner(by);
	} else if (kept.sel == ON_PATTERN) {
		choose(next_pattern(kept.number, by));
		if (!synth.runs && !guard_must_pause())
			start(1);
	} else if (kept.sel < ON_VOLUME) {
		value(by);
	} else {
		does(by);
	}
}

/* While a minute is recorded: Back and Play end it, and nothing is left of it */
static void key_recording(int k)
{
	if (k == KEY_BACK || k == KEY_PLAY || k == KEY_POWER) {
		minute_ends(0);
		taken(0);
	}
}

static int back(void)
{
	if (kept.sel <= ON_PATTERN)
		return 0;
	kept.sel = (uint8_t)(SHAPES - 1 - kept.who);
	app_draw(0, LCD_H);
	return 1;
}

static int key(int k)
{
	if (k == KEY_YES) {
		deleted();
		return 1;
	}
	if (takes) {
		key_recording(k);
		return 1;
	}
	if (k == KEY_PLAY && kept.sel >= ON_TAPE) /* these two do something: Play lets them, as in every list */
		k = KEY_NEXT;
	switch (k) {
	case KEY_BACK:
		return back();
	case KEY_POWER:
		resume = synth.runs;
		silence();
		break;
	case KEY_PLAY:
		if (synth.runs)
			synth.runs = 0; /* what has sounded rings out: tick() ends it */
		else
			start(1);
		break;
	case KEY_MENU:
		walk(-1);
		break;
	case KEY_DOWN:
		walk(1);
		break;
	case KEY_NEXT:
	case KEY_FWD:
		change(1);
		break;
	case KEY_PREV:
	case KEY_RWD:
		change(-1);
	}
	return 1;
}

/* A minute is recorded, faster than it would sound: the light on its row grows with it */
static void recording(void)
{
	app_awake();
	const char *what = minute_goes();
	uint8_t wide = (uint8_t)(17 + minute_part(103));
	if (what)
		taken(what);
	else if (wide != takes)
		takes = wide, app_draw(rows_y(ON_TAPE) - GLOW, ROW_TALL + 2 * GLOW);
}

static void sound_tick(void)
{
	if (resume) /* the power menu is left again */
		start(0);
	resume = 0;
	if (sounds && guard_must_pause()) {
		silence();
		app_play(0);
	}
	pump();
	if (sounds && synth.quiet > 40) /* it has rung out */
		silence();
}

/* The shapes, as often as the sound leaves time for them, and the line below them if that has changed */
static void picture(void)
{
	static uint32_t drawn, last;
	uint32_t t = (uint32_t)hears();
	int flashes = 0;
	for (int s = 0; s < SHAPES; s++)
		flashes |= clock_ms() - struck_t[s] < 400;
	if (line_new)
		app_draw(LINE_Y - GLOW, LCD_H - LINE_Y + GLOW);
	if (clock_ms() - drawn < 30 || (sounds && waiting < 2) || (t == last && !flashes))
		return;
	drawn = clock_ms();
	last = t;
	look_now();
	app_draw(TOP, SHAPES_H);
}

static void tick(void)
{
	guard_poll();
	guard_take_event();
	app_busy = takes ? 2 : sounds; /* so it goes on in the dark, and an alarm waits for a recording */
	if (takes) {
		recording();
		return;
	}
	sound_tick();
	int due = save_at && (int32_t)(clock_ms() - save_at) > 0;
	if (due && !(sounds && nand_due())) /* the player's own storage would take seconds then, and that would be heard */
		write_kept();
	feel();
	if (dark)
		return;
	if (clock_ms() - hand_t < 180000 && synth.runs)
		app_awake();
	if (hint_at && (int32_t)(clock_ms() - hint_at) > 0 && pace.there == AWAKE && !ui_told()) {
		hint_at = 0;
		app_say("Shake for a new one");
	}
	if (kept.sel <= ON_PATTERN)
		picture();
	line_new = 0;
}

APP_HEAD app_pulse = { APP_MAGIC, open, scene, key, tick, close, 1, 1, 0 };
