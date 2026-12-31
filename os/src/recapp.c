/* Records with the microphone. The Recorder's list (memos.c) opens this when a new recording is to begin, and it leads back there. It has
 * the sound and the keys for itself, and is worked by main.c (recapp.h): Recording, Paused, and a page if something has gone wrong. One
 * scene draws them; while it records only the parts that move are repainted. */
#include <string.h>
#include "recapp.h"
#include "alarm.h"
#include "app.h"
#include "bt.h"
#include "library.h"
#include "nand.h"
#include "place.h"
#include "crash.h" /* LAST */
#include "ui.h"
#include "keys.h"
#include "adc.h"
#include "recorder.h"
#include "sd.h"
#include "ff.h"
#include "player.h"
#define NEON_PEN /* no signs of its own */
#define NEON_FIRST PENS
#include "neon.h"

/* ---- layout ---- */
#define TIME_Y 18        /* with the light around the figures */
#define TIME_H 42
#define BARS 43          /* two pixels each, and one between them */
#define WAVE_Y 97        /* the middle of the wave.. */
#define WAVE_H 32        /* ..and how high and low it goes from there */
#define FLAG_Y 60        /* where the marks in it begin.. */
#define FLAG_H 74        /* ..and how long they are */
#define LOUD 220         /* from there on it may be too loud */

enum { RS_REC, RS_PAUSED, RS_FULL };

static int rs;

APP_HEAD app_mic = { .magic = APP_MAGIC }; /* main.c calls it directly */

/* ---- file bookkeeping ---- */
static const char *fdir; /* the folder: on the card, or in the player's own storage */
static int own;          /* it is there */
static char title[16];   /* "Memo 1" */
static char fpath[24];   /* "1:/REC/MEMO0001.WAV" */
static int fnum = 1;
static int marks;

/* ---- what is on the screen: it stays the same while that is drawn piece by piece ---- */
static uint32_t heard;   /* rec_heard() */
static uint32_t secs;
static uint64_t flags;   /* the marks: bit 0 belongs to the newest bar */
static int headset;      /* bt_state, for the sign of the headphones */
static uint32_t looked;  /* paused: when the storage was last looked after */

static void scene(void);
static void show(void) { gfx_paint(scene, 0, LCD_H); }
static void show_wave(void) { gfx_paint(scene, FLAG_Y, FLAG_H); }

/* ---------- tiny string helpers (no printf on this box) ---------- */

static char *cp(char *p, const char *s)
{
	while (*s)
		*p++ = *s++;
	*p = 0;
	return p;
}

/* h:mm:ss, as the file with the marks has it */
static char *hms(char *b, uint32_t s)
{
	num_str(b, s / 3600);
	char *p = b + strlen(b);
	for (int i = 0; i < 2; i++, s = s % 60 * 60) { /* minutes, then seconds */
		uint32_t v = s / 60 % 60;
		*p++ = ':';
		*p++ = (char)('0' + v / 10);
		*p++ = (char)('0' + v % 10);
	}
	*p = 0;
	return b;
}

static void num4(char *b, int v) /* zero-padded 4 digits */
{
	b[4] = 0;
	for (int i = 3; i >= 0; i--, v /= 10)
		b[i] = (char)('0' + v % 10);
}

/* ---------- before it begins ---------- */

/* The next free number, of both storages: they are shown together (older recordings are called LECT####). After 9999 one that
 * has become free again. 0 = all are used; recapp_open() turns that into the Name limit screen instead of overwriting a recording.
 * An empty file, or a header alone, is what is left of one that the power cut off in its first seconds: away with it. */
static int next_num(void)
{
	uint8_t *taken = memset(shared_buf, 0, 10000 / 8);
	DIR d;
	FILINFO fno;
	int max = 0;
	for (int s = 0; s < STORES; s++) {
		const char *dir = s == OWN ? "1:" REC_DIR : REC_DIR;
		if (!HAS(s) || f_opendir(&d, dir) != FR_OK)
			continue;
		while (f_readdir(&d, &fno) == FR_OK && fno.fname[0]) {
			const char *n = fno.fname;
			uint32_t w;
			memcpy(&w, n, 4);
			w &= 0xdfdfdfdf; /* in small letters it is in the way as well */
			if (w != 0x4f4d454d && w != 0x5443454c) /* MEMO, LECT */
				continue;
			int v = 0, i = 4;
			for (; i < 8 && n[i] >= '0' && n[i] <= '9'; i++)
				v = v * 10 + (n[i] - '0');
			if (i < 8)
				continue;
			if ((!fno.fsize || fno.fsize == REC_HEAD) && !(fno.fattrib & AM_DIR) && !strcmp(n + 8, ".WAV")) {
				cp(cp(cp(fpath, dir), "/"), n);
				f_unlink(fpath);
				continue;
			}
			taken[v / 8] |= (uint8_t)(1 << v % 8);
			max = v > max ? v : max;
		}
		f_closedir(&d);
	}
	if (max < 9999)
		return max + 1;
	for (max = 1; max < 10000 && taken[max / 8] >> max % 8 & 1; max++)
		;
	return max < 10000 ? max : 0;
}

static void build_names(void)
{
	fnum = next_num();
	char *p = cp(cp(fpath, fdir), "/MEMO");
	num4(p, fnum);
	cp(p + 4, ".WAV");
	num_str(cp(title, "Memo "), (uint32_t)fnum);
	marks = 0;
}

/* ---------- full / write error / other engine failures ---------- */

static const char *err_title, *err_hint; /* what has happened, and what to do now */
static const struct icon *err_sign;

/* Pick honest wording for the engine's error code instead of calling everything full. */
static void set_engine_error(int e)
{
	err_sign = e == -4 || e == -5 ? &i_mic : own ? &s_player : &i_card;
	err_title = "Can't save";
	err_hint = !own ? "Try another card" : LAST->how == REPAIRED ? "Restart the player" : "The player restarts"; /* store_tick(), when this is left */
	if (!own && !disk_card()) {
		err_title = "Card removed";
		err_hint = "Put it back in";
		err_sign = &i_card;
	} else if (e == -4 || e == -5) {
		err_title = "No microphone";
		err_hint = "Try again";
	} else if (e == -6) {
		err_title = own ? "Storage full" : "Card full";
		err_hint = "Delete something";
	} else if (e == -8) {
		err_title = "Too long";
		err_hint = "Begin a new one";
	}
}

/* Leave the recording states for the error screen, remembering how much landed. */
static void fail_to_error(int e)
{
	set_engine_error(e);
	rs = RS_FULL;
	show();
	recapp_light();
}

/* ---------- the screens ---------- */

/* What was heard in the last three seconds: a bar for each piece, the newest at the right and in full light. They are the level as well:
 * where it was too loud their ends are red. A bar ends round, and between two rows of pixels. */
static void wave(void)
{
	for (int i = 0; i < BARS; i++) {
		int loud = rec_level(heard - BARS + (uint32_t)i), high = 16 + (int)(g_root((float)loud) * (WAVE_H - 1)); /* in 16ths of a pixel */
		int light = rs == RS_REC ? 6 + i * 10 / (BARS - 1) : 6;
		uint16_t bar = g_mix(T->bg, T->accent, light), end = loud < LOUD ? bar : g_mix(T->bg, T->rec, light);
		for (int y = g_y0; y < g_y1; y++) {
			int from = 16 * (y < WAVE_Y ? WAVE_Y - 1 - y : y - WAVE_Y), k = high - from;
			uint16_t *p = g_line(y) + i * 3, c = k < 64 ? end : bar;
			if (k > 0) {
				k = k < 16 ? k * 3 / 4 : k < 32 ? 8 + k / 4 : 16;
				p[0] = g_mix(p[0], c, k);
				p[1] = g_mix(p[1], c, k);
			}
		}
	}
	for (int i = 0; i < BARS; i++) {
		if (!(flags >> (BARS - 1 - i) & 1))
			continue;
		g_alpha = 9;
		g_rect(i * 3, FLAG_Y, 1, FLAG_H, T->text);
		g_alpha = 16;
		for (int j = 0; j < 7; j++)
			g_rect(i * 3 + 1, FLAG_Y + j, j < 4 ? 2 * j + 1 : 13 - 2 * j, 1, T->text);
	}
}

static uint32_t ends;     /* seconds for which there was room as it began; 0: nobody knows */
static uint8_t left = 99; /* minutes of them that are left, if they are few */

static int look_ahead(void)
{
	uint32_t was = left, n = ends > secs ? ends - secs : 0;
	left = ends && n < 600 ? (uint8_t)(n / 60) : 99;
	return left != was;
}

/* A red light that swells and fades once a second, and what is being recorded, or in the last ten minutes how long it can go on. Beside many signs at the right there is only room for its
 * number, or for the sign of a pause. */
static void headline(void)
{
	int runs = rs == RS_REC, right = ui_status(0, 0), k = (int)(heard % 16);
	if (!right || !g_hit(0, HDR_H))
		return;
	uint16_t red = g_mix(T->bg, ui_rec(), !runs ? 6 : k < 8 ? 16 - k : k);
	if (runs)
		g_lit(7, 6, 7, 7, 3, red, 1);
	g_rrect(7, 6, 7, 7, 3, red);
	char b[16];
	const char *says = runs ? title : "Paused";
	if (runs && left < 99) {
		num_str(b, left);
		cp(b + strlen(b), " min left");
		says = left ? b : "Nearly full";
	}
	int fits = g_width(&f_body, says) <= right - 18;
	if (runs || fits)
		ui_text(&f_body, 18, 2, right - 18, fits ? says : title + 5, runs ? T->text : T->dim, 0);
	else
		g_icon(&k_pause, 18, 5, T->dim);
}

/* It has ended by itself: why, what has become of it, and what is lost, or else what to do. */
static void ended(void)
{
	char b[32];
	uint32_t safe = rec_kept_secs(); /* f_sync() was done with that: so much can be played, wherever its card is now */
	int all = rec_finalized() && rec_pcm_bytes(); /* finalize() really wrote the header, synced and closed, and there is anything in it */
	ui_center(2, &f_body, fnum ? "Recording stopped" : "Recorder", T->dim);
	g_large(err_sign, 40, 23, 48, T->rec);
	ui_center(76, &f_bold, err_title, T->rec);
	if (!fnum) {
		ui_center(92, &f_bold, "recordings", T->rec);
	} else {
		if (all)
			cp(cp(b, title), " is saved");
		else if (safe)
			time_str(cp(b, "Saved up to "), safe);
		else
			cp(b, "Memo not saved");
		ui_center(97, &f_body, b, T->text);
	}
	if (!all && safe && secs > safe && !own) { /* the player's own storage has to say that it starts anew */
		num_str(cp(b, "The last "), secs - safe);
		cp(b + strlen(b), secs - safe > 1 ? " s are lost" : " s is lost");
		ui_center(115, &f_body, b, T->dim);
	} else {
		ui_center(115, &f_body, err_hint, T->dim);
	}
	ui_button(3, KEY_Y, &k_back, "Back");
}

static void scene(void)
{
	char b[24];
	int runs = rs == RS_REC;
	g_grad(T->bg, T->bg2);
	if (rs != RS_FULL) {
		headline();
		if (g_hit(TIME_Y, TIME_H)) {
			time_str(b, secs);
			figures(b, 64, TIME_Y + TIME_H / 2, 32, 112, runs ? T->text : T->dim, runs ? 5 : 0);
		}
		if (g_hit(FLAG_Y, FLAG_H))
			wave();
		ui_button(54, KEY_Y, runs ? &k_pause : 0, 0); /* first of all, because it shines when it is red */
		ui_button(3, KEY_Y, &k_back, "Save");
		ui_button(-3, KEY_Y, &k_menu, "Mark");
	} else {
		ended();
	}
	recapp_message();
}

/* What moves: the wave and the red light, and once a second the time. After a slow write to the card there are several new bars at once. */
static void rec_update(void)
{
	uint32_t was = secs, fresh = rec_heard() - heard;
	flags = fresh < 64 ? flags << fresh : 0;
	heard += fresh;
	secs = rec_secs();
	if (dark) /* recapp_redraw() comes when it is on again */
		return;
	gfx_box(scene, 0, 0, 20, HDR_H);
	show_wave();
	if (secs != was)
		gfx_paint(scene, TIME_Y, TIME_H);
	if (secs != was && look_ahead())
		gfx_paint(scene, 0, HDR_H);
}

/* ---------- marks: a plain text sidecar with the seconds of each M press ---------- */

/* Adds "h:mm:ss MARK n" to the sidecar, which is written with the next piece of the recording that is made safe. */
static int mark_add(void)
{
	char t[32];
	hms(t, rec_secs());
	num_str(cp(t + strlen(t), " MARK "), (uint32_t)marks + 1);
	strcpy(t + strlen(t), "\n");
	if (!rec_mark(t))
		return 0;
	marks++;
	flags |= 4; /* its flag begins two bars before the edge: there is room for all of it */
	return 1;
}

/* ---------- transitions ---------- */

/* It has ended, and its list is next. An alarm comes first, and leads there as well (main.c). What it has cut short goes on afterwards:
 * the Clock presses Play then, so the row for a new one has to be highlighted. */
static int over(void)
{
	app_page = rec_finalized() ? PAGE_SAVED : 0;
	if (!ringing) {
		app_next = NEXT_APPS(APP_RECORDER, -1);
	} else {
		ringing = (uint8_t)((ringing & ~THEN_APP) | (APP_RECORDER + 1));
		if (rs == RS_REC) {
			ringing |= THEN_RECORD;
			app_page = 0;
		}
	}
	return 0;
}

/* 0 = that was all; 1 = there is something to be read first */
static int finish(void)
{
	rec_stop();
	/* That it is saved is only said when the engine has confirmed header, sync and close. */
	if (rec_error() || !rec_finalized()) {
		fail_to_error(rec_error() ? rec_error() : -7);
		return 1;
	}
	over();
	if (rec_pcm_bytes() < REC_RATE * 2) { /* less than a second: nobody wanted that */
		app_page = 0;
		f_unlink(fpath);
		strcpy(strrchr(fpath, '.'), ".MRK");
		f_unlink(fpath);
	}
	if (!ringing)
		app_say(!app_page ? "Too short, not kept" : rec_marks_lost() ? "Marks not saved" : "Saved");
	return 0;
}

/* All 9999 numbers are taken: refuse rather than wrap to 1 and overwrite. */
static void draw_name_limit(void)
{
	err_title = "Too many";
	err_hint = "Delete old ones";
	err_sign = &i_mic;
	rs = RS_FULL;
	show();
}

void recapp_open(void)
{
	ui_hush(); /* "Getting ready" is over when this is drawn */
	fdir = rec_dir();
	if (!fdir) /* gone in this moment */
		fdir = REC_DIR;
	own = store_of(fdir) == OWN;
	FRESULT made = f_mkdir(fdir); /* it may exist already */
	build_names();
	/* The list has done all this in advance, if there was time. Now only that is left that would keep its storage busy while the first
	 * words are spoken. */
	while (own && nand_due() && nand_tidy(1))
		;
	int64_t room = place_room(fdir);
	ends = room < 0 || room >> 32 ? 0 : (uint32_t)room / (REC_RATE * 2);
	if (!own) /* a card says itself when it is full */
		room = -1;
	DWORD begin = place_find(fdir, (uint32_t *)(void *)shared_buf);
	if (!fnum)
		draw_name_limit();
	else if (made == FR_DENIED || rec_start(fpath, REC_RATE, room >= 0 && room < 0xffffffff ? (uint32_t)room : 0xffffffff, begin))
		fail_to_error(made == FR_DENIED ? -6 : rec_error()); /* no room for the folder */
	else
		show();
}

/* ---------- per-iteration work ---------- */

#ifdef SIM
void sim_settled(void (*redraw)(void), int moves); /* sim.c: what is on show must be what a full redraw gives */
#endif

void recapp_pump(void)
{
#ifdef SIM
	if (!dark)
		sim_settled(show, 0);
#endif
	if (rs == RS_REC) {
		int r = rec_pump();
		if (r < 0)
			fail_to_error(rec_error());
		if (r <= 0)
			return;
		rec_update();
	} else if (rs == RS_PAUSED && clock_ms() - looked > 500) {
		looked = clock_ms();
		rec_tidy();
		if (!own && !sd_here() && disk_card() != 1) { /* asked twice. It cannot go on, and that is said before somebody speaks into it */
			rec_stop();
			fail_to_error(rec_error());
		}
	}
	if (headset != bt_state && !dark) { /* they have gone, or are back */
		headset = bt_state;
		recapp_title();
	}
}

/* ---------- keys ---------- */

/* 0 = back to the list. Next and Prev do nothing here: they are pressed by mistake, and would end what cannot be repeated. */
int recapp_key(int k)
{
	if (rs == RS_FULL)
		return k == KEY_BACK || k == KEY_PREV ? over() : 1;
	if (k == KEY_BACK)
		return finish();
	if (k == KEY_PLAY && rs == RS_REC) {
		if (rec_pause()) { /* the card has stopped to take anything */
			fail_to_error(rec_error());
			return 1;
		}
		rs = RS_PAUSED;
		looked = clock_ms();
		secs = rec_secs();
		show();
	} else if (k == KEY_PLAY) {
		if (rec_resume()) {
			app_say("Paused: try again"); /* what it has is safe, and the pause goes on */
			return 1;
		}
		ui_hush(); /* the try before may have said that */
		rs = RS_REC;
		show();
	} else if (k == KEY_MENU && !(flags & 4)) { /* there is one just here */
		if (mark_add()) /* only acknowledge a mark that really landed */
			show_wave();
		else
			app_say("Can't set a mark");
	}
	return 1;
}

void recapp_redraw(void) { show(); }
int recapp_busy(void) { return rs == RS_REC; }
void recapp_title(void) { gfx_paint(scene, 0, HDR_H); }
