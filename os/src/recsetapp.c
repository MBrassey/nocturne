/* How the Recorder records: how good it is to sound, where it goes, and whether noise is taken away. Next leads here from its disc (memos.c), and Back
 * leads there again. Above the rows the sound can be seen on its way: from the microphone through a solid that turns, with the more edges the better
 * the quality is, to the card or into the player. The dust that comes along is the noise: the filter keeps it back.
 *
 * What is chosen counts for the next recording. The radio takes the quality and the place from here as well (tapes.c). */
#include <string.h>
#include "app.h"
#include "library.h"
#include "nand.h"
#include "keys.h"
#include "place.h"
#include "recorder.h"
#include "sd.h"
#include "settings.h"
#include "style.h"
#include "ui.h"
#include "solid.h"

enum { QUALITY, PLACE, FILTER, ALL };
#define PITCH 21        /* a row is so high, and the one that is highlighted has a second line */
#define MORE 17
#define FIRST (LCD_H - 7 - MORE - ALL * PITCH)
#define STAGE_Y 19      /* what is above them */
#define STAGE_H (FIRST - 2 - STAGE_Y)
#define MID (STAGE_Y + STAGE_H / 2)
#define SIZE 22         /* of the solid, half of it */
#define FRAME 45        /* ms from picture to picture */
#define SLIDE 110       /* so long the light is on its way */
#define BEGUN 36        /* a quarter of that is over with the first picture (as in memos.c) */

static int open(void), key(int k);
static void scene(void), tick(void), save(void);
APP_HEAD app_recset = { APP_MAGIC, open, scene, key, tick, save, 0, 0, 0 };

static int at;                   /* the row that is highlighted */
static int begin[ALL + 1], glide; /* where the rows and the light come from; 64ths of the way that are left */
static uint32_t slide_t;         /* since when */
static uint32_t drawn, now;      /* when the last picture was made; the time that it shows */
static uint32_t turned;          /* when a value was changed last: the solid has grown out of a point since then */
static char line[TR_ROOM];       /* what is said about the highlighted one */
static const char *no_other;     /* why it cannot go anywhere else now, or 0 */
static uint32_t unsaved;         /* when a button was pressed last, if something has been chosen since it was written; or 0 */
static int told;                 /* that what is chosen is not kept: once is enough */
static int inside;               /* 1 = the next one goes into the player, wherever it was to go */
static uint32_t seen;            /* changes() when that was looked up */

/* This changes when a card comes or goes, and when the player's own storage takes nothing any more */
static uint32_t changes(void) { return store_rev * 2 + (uint32_t)can_write(OWN); }

static int quality(void) { int q = set.record & REC_QUALITY; return q == REC_QUALITY ? REC_GOOD : q; }

/* The second line of the row. How much a recording takes; for how long there is room; or what the filter does */
static void tell(void)
{
	int kbps = REC_KBPS;
	const char *dir = place_dir();
	line[0] = 0;
	seen = changes();
	inside = dir ? store_of(dir) == OWN : (set.record & REC_PLAYER) != 0;
	if (at == QUALITY) {
		tr_num(line, "_ MB an hour", (REC_BYTES(kbps) * 36 + 5000) / 10000);
	} else if (at == FILTER) {
		strcpy(line, tr(set.record & REC_FILTER ? "Voices stand out" : "All sounds stay"));
	} else {
		int room = dir ? place_room(dir) : -1;
		no_other = can_write(inside ? CARD : OWN) ? 0 : inside || !dir ? no_place() : or_closed("Can't save there");
		uint32_t min = room > 0 ? (uint32_t)room / (REC_BYTES(kbps) * 60 / 1024 + 1) : 0;
		if (!dir) /* what helps is told in the title line, where there is more room, as soon as somebody wants to change it */
			strcpy(line, tr(!inside && !HAS(CARD) ? "No card" : "Can't save there"));
		else if (room >= 0)
			tr_num(line, !min ? "Nearly full" : min < 120 ? "_ min free" : "_ hours free", min < 120 ? min : min / 60);
	}
}

/* ---------- the way of the sound ---------- */

/* A point of light, 16 = as bright as it can be */
static void spark(int x, int y, int light, uint16_t c)
{
	g_alpha = light > 16 ? 16 : light;
	g_rect(x, y, 1, 1, c);
	g_alpha = 16;
}

static uint32_t dice(uint32_t n) { n = (n ^ n >> 7) * 0x9e3779b1u; return n ^ n >> 15; }

/* Points that drift to the right all the way, or with the filter only up to the solid */
static void dust(void)
{
	for (uint32_t i = 0; i < 40; i++) {
		uint32_t is = dice(i + 1), life = 1400 + is % 1500, t = now + (is >> 8 & 4095), part = t % life * 256 / life, again = dice(i * 31 + t / life);
		int x = 20 + (int)(again % 78 + part * 14 / 256), y = MID - 19 + (int)(again >> 9) % 36 + ((sine((int)(part * 256 + is)) * 3) >> 14);
		if (x < 62 - SIZE || !(set.record & REC_FILTER))
			spark(x, y, part < 64 ? (int)part / 5 : (int)(256 - part) / 15, T->text);
	}
}

/* The sound, as it swings: a line of light from x to end, and as loud as somebody who speaks. fine: with what is only heard in a good recording */
static void sound(int x, int end, int fine)
{
	int last[3] = { 0 };
	for (int i = x; i <= end; i++) {
		int t = (int)now * 40 - i * 1100, loud = sine(t / 3) + sine(t / 5 + 9000) / 2 + 16384, edge = i - x < end - i ? i - x : end - i;
		loud = (loud < 0 ? 0 : loud / 190) + 12;                             /* in 16ths of a pixel: up to 13 of them, and less at both ends */
		int y = sine((int)now * 90 - i * 5200) * loud >> 14;
		if (fine)
			y += (sine((int)now * 170 - i * 13500) * loud >> 14) / 3;
		int is[3] = { i * 16 + 8, MID * 16 + 8 + y * (edge < 6 ? edge : 6) / 6, 90 + 27 * (edge < 6 ? edge : 6) };
		if (i > x) {
			int upto[3] = { is[0] - 1, is[1], is[2] };
			solid_line(last, upto);
		}
		memcpy(last, is, sizeof(last));
	}
}

/* What has been made of it leaves in small pieces, the better the more of them */
static void pieces(int x, int end)
{
	static const uint8_t apart[] = { [REC_GOOD] = 7, [REC_SMALL] = 12, [REC_BEST] = 4 };
	int gap = apart[quality()];
	for (int i = x + (int)(now / 40 % (uint32_t)gap); i < end; i += gap) {
		int k = i - x < end - i ? i - x : end - i;
		for (int j = -1; j < 2; j++)
			spark(i, MID + j * (gap < 6 ? 4 : 3), k > 4 ? 16 : k * 4, j ? T->accent : T->text);
	}
}

static void stage(void)
{
	static const uint8_t shape[] = { [REC_GOOD] = DODECAHEDRON, [REC_SMALL] = TETRAHEDRON, [REC_BEST] = TESSERACT };
	int old = (int)(now - turned), size = old < 300 ? 8 + old * (SIZE - 8) / 300 : SIZE;
	if (!g_hit(STAGE_Y, STAGE_H))
		return;
	g_icon(&s_mic, 7, MID - 6, T->accent);
	g_icon(inside ? &s_player : &s_card, 105, MID - 6, T->accent);
	const char *is = REC_KBPS ? "MP3" : "WAV";
	g_text(&f_body, 111 - g_width(&f_body, is) / 2, MID + 9, is, T->dim);
	dust();
	pieces(66 + SIZE, 103);
	solid(shape[quality()], 64 * 16, MID * 16 + 8, size * 16, (int)(now * 9), 4200 + sine((int)now * 5) / 9, 0, 16);
	sound(21, 65 - SIZE, quality() != REC_SMALL); /* behind the solid, which has made the colors */
}

/* ---------- the rows ---------- */

static const char *name(int i) { return i == QUALITY ? "Quality" : i == PLACE ? "Save to" : "Noise filter"; }
static const char *value(int i)
{
	int q = quality();
	return i == QUALITY ? q == REC_BEST ? "Best" : q == REC_SMALL ? "Small" : "Good" : i == PLACE ? inside ? "Player" : "SD card" :
		set.record & REC_FILTER ? "On" : "Off";
}

/* Where row i is now; ALL: the light */
static int spot(int i)
{
	int to = i == ALL ? FIRST + at * PITCH : FIRST + i * PITCH + (i > at) * MORE;
	return to + (begin[i] - to) * glide / 64;
}

static void rows(int on)
{
	for (int i = 0; i < ALL; i++) {
		int y = spot(i), room = (i + 1 < ALL ? spot(i + 1) : LCD_H) - y;
		if (!g_hit(y, PITCH + MORE))
			continue;
		const char *is = value(i), *of = name(i);
		int w = g_width(&f_body, is);
		FIT_BOTH(&f_body, of, is, 104);
		g_text(i == at && g_width(&f_bold, of) + w <= 100 ? &f_bold : &f_body, 11, y + 2, of, on ? T->sel_text : T->text);
		g_text(&f_body, 117 - w, y + 2, is, on ? T->sel_text : T->dim);
		if (i != at)
			continue;
		FIT(&f_body, line, 106);
		if (on && room > PITCH + MORE / 2) /* the row below has made room for it. It gets clear while the light comes */
			g_text(&f_body, 11, y + 18, line, g_mix(T->sel, T->sel_text, 16 - glide * 3 / 8));
	}
}

static void scene(void)
{
	int y = spot(ALL);
	style_waves();
	ui_status("Recorder", T->dim);
	stage();
	g_lit(3, y, 122, PITCH + MORE - 2, 12, T->sel, 1);
	rows(0);
	g_lit(3, y, 122, PITCH + MORE - 2, 12, T->sel, 0);
	g_only(3, y, 122, PITCH + MORE - 2);
	rows(1);
	g_only(0, 0, LCD_W, LCD_H);
}

/* ---------- what can be done ---------- */

static int open(void)
{
	at = QUALITY;
	told = 0;
	now = turned = clock_ms();
	tell();
	return 1;
}

/* What is chosen here is in the file alone, and that may stay as it is until the next good start: this is said once */
static void warn(void)
{
	const char *why = or_closed(0);
	if (why && !told && !can_write(store_of(own_file("/A02OS.CFG"))))
		app_say(why);
	told |= why != 0;
}

static void change(void)
{
	static const uint8_t order[] = { REC_SMALL, REC_GOOD, REC_BEST };
	int q = quality(), v = 0, other = 0;
	if (at == QUALITY) {
		while (order[v] != q)
			v++;
		q = order[next_value(v, 3)];
		now = turned = clock_ms();
	} else if (at == FILTER) {
		other = REC_FILTER;
	} else {
		uint8_t was = set.record;
		if (!no_other) {
			set.record = (uint8_t)((was & REC_FILTER) | (inside ? 0 : REC_PLAYER));
			const char *dir = place_dir();
			if (dir && store_of(dir) == inside)
				no_other = inside ? "The card is full" : "The player is full";
		}
		if (no_other) {
			app_say(no_other);
			set.record = was;
			return;
		}
	}
	set.record = (uint8_t)(((set.record & ~REC_QUALITY) | q) ^ other); /* never REC_QUALITY again: all of this is chosen now */
	tell();
	app_draw(HDR_H, LCD_H);
	warn();
	unsaved = 1;
}

/* A slow card takes half a second for that, in which no button is noticed: so not before a second without one, or when the page is left */
static void save(void)
{
	if (!unsaved)
		return;
	unsaved = 0;
	settings_save();
	warn();
}

static int key(int k)
{
	if (k == KEY_MENU || k == KEY_DOWN) {
		int old[ALL + 1];
		for (int i = 0; i <= ALL; i++)
			old[i] = spot(i);
		memcpy(begin, old, sizeof(begin));
		at = (at + (k == KEY_DOWN ? 1 : ALL - 1)) % ALL;
		tell();
		glide = BEGUN;
		slide_t = clock_ms() - SLIDE / 4;
	} else if (k == KEY_PLAY || k == KEY_NEXT || k == KEY_PREV) {
		change();
	}
	if (unsaved)
		unsaved = not_0(clock_ms());
	return k != KEY_BACK;
}

static void tick(void)
{
	uint32_t ms = clock_ms();
	if (unsaved && ms - unsaved > 1000)
		save();
	if (seen != changes()) {
		tell();
		app_draw(HDR_H, LCD_H);
	}
	if (glide) {
		int rest = ms - slide_t < SLIDE ? (int)(SLIDE - (ms - slide_t)) : 0;
		glide = rest * rest * 64 / (SLIDE * SLIDE);
		app_draw(FIRST - GLOW, LCD_H);
	}
	if (ms - drawn < FRAME)
		return;
	drawn = now = ms;
	app_draw(STAGE_Y, STAGE_H);
}
