/* Records with the microphone. The Recorder's list (memos.c) opens this when a new recording is to begin, and it leads back there. It has
 * the sound and the keys for itself, and is worked by the shell (recapp.h): Recording, Paused, and a page if something has gone wrong. One
 * scene draws them; while it records only the parts that move are repainted. */
#include <string.h>
#include "recapp.h"
#include "alarm.h"
#include "app.h"
#include "bt.h"
#include "library.h"
#include "load.h"
#include "codec.h"
#include "settings.h"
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
#define WAVE_Y 92        /* the middle of the wave.. */
#define WAVE_H 29        /* ..and how high and low it goes from there */
#define FLAG_Y 58        /* where the marks in it begin.. */
#define FLAG_H 66        /* ..and how long they are */
#define ROOM_Y 124       /* what it becomes, and for how long there is room */
#define LOUD 220         /* from there on it may be too loud */

enum { RS_REC, RS_PAUSED, RS_FULL };
static int rs;

#define TOO_MANY 1 /* beside the faults of recorder.h: all 9999 numbers are taken */

APP_HEAD app_mic = { .magic = APP_MAGIC }; /* the shell calls it directly */

/* ---- file bookkeeping ---- */
static const char *fdir; /* the folder: on the card, or in the player's own storage */
static int own;          /* it is there */
static int kbps, clean;  /* of MP3; 0 = WAV. clean: the noise filter is on */
static char title[TR_ROOM]; /* "Memo 1" */
static char fpath[24];   /* "1:/REC/MEMO0001.MP3" */
static int fnum = 1;
static int marks;

/* ---- what is on the screen: it stays the same while that is drawn piece by piece ---- */
static uint32_t heard;   /* rec_heard() */
static uint32_t secs;
static uint64_t flags;   /* the marks: bit 0 belongs to the newest bar */
static int headset;      /* bt_state, for the sign of the headphones */
static int told;         /* that parts are missing */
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

static REC_BEGINS void num4(char *b, int v) /* zero-padded 4 digits */
{
	b[4] = 0;
	for (int i = 3; i >= 0; i--, v /= 10)
		b[i] = (char)('0' + v % 10);
}

/* ---------- before it begins ---------- */

/* The next free number, of both storages: they are shown together (older recordings are called LECT####). After 9999 one that
 * has become free again. 0 = all are used; recapp_open() turns that into the Name limit screen instead of overwriting a recording.
 * An empty file, or a header alone, is what is left of one that the power cut off in its first seconds: away with it. */
static REC_BEGINS int next_num(void)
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
			if ((!fno.fsize || fno.fsize == REC_HEAD) && !(fno.fattrib & AM_DIR) && (!strcmp(n + 8, ".WAV") || (w == 0x4f4d454d && !strcmp(n + 8, ".MP3")))) {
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

static REC_BEGINS void build_names(void)
{
	fnum = next_num();
	char *p = cp(cp(fpath, fdir), "/MEMO");
	num4(p, fnum);
	cp(p + 4, kbps ? ".MP3" : ".WAV");
	tr_num(title, "Memo _", (uint32_t)fnum);
	marks = 0;
}

/* ---------- full / write error / other engine failures ---------- */

static const char *err_title, *err_hint; /* what has happened, and what to do now */
static const struct icon *err_sign;
static uint32_t failed_t; /* since when that can be read */

/* Pick honest wording for the engine's error code instead of calling everything full. */
static void set_engine_error(int e)
{
	int deaf = e == REC_NO_MIC || e == REC_MIC_LOST;
	err_sign = deaf ? &i_mic : own ? &s_player : &i_card;
	err_title = "Can't save";
	/* else it does that by itself when nobody looks: store_tick(). Below 0 it has done so already, and that did not help; nor does it with a weak battery */
	err_hint = !own ? "Try another card" : nand_closed() < 0 || battery_weak() ? or_closed("Restart the player") : "Restart the player";
	if (!own && !disk_card()) {
		err_title = "Card removed";
		err_hint = "Put it back in";
		err_sign = &i_card;
	} else if (deaf) {
		err_title = "No microphone";
		err_hint = "Try again";
	} else if (e == REC_TOO_LONG) {
		err_title = "Too long";
		err_hint = "Begin a new one";
	} else if (e == TOO_MANY) {
		err_title = "Too many";
		err_hint = "Delete old ones";
		err_sign = &i_mic;
	} else {
		if (e == REC_FULL) {
			err_title = own ? "Storage full" : "Card full";
			err_hint = "Delete something";
		}
		const char *next = place_else(fdir);
		if (next && place_room(next) > 0)
			err_hint = own ? "The card has room" : "The player has room";
	}
}

/* Leave the recording states for the error screen, remembering how much landed. */
static void fail_to_error(int e)
{
	set_engine_error(e);
	rs = RS_FULL;
	show();
	failed_t = clock_ms();
	recapp_light();
}

/* ---------- the screens ---------- */

/* The flag of a mark, 8 pixels wide with its pole. Where the word for it is too long it says the same. */
static void flag_sign(int x, int y, int pole, uint16_t c)
{
	g_rect(x, y, 1, pole, c);
	for (int i = 0; i < 7; i++)
		g_rect(x + 1, y + i, i < 4 ? 2 * i + 1 : 13 - 2 * i, 1, c);
}

/* A bar for each piece, the newest at the right and in full light. It ends round, and between two rows of pixels, and red if that was too loud.
 * noise: with what the filter has taken away, only just to be seen */
static void bars(int noise)
{
	for (int i = 0; i < BARS; i++) {
		int loud = rec_level(heard - BARS + (uint32_t)i, noise), high = 16 + (int)(g_root((float)loud) * (WAVE_H - 1)); /* in 16ths of a pixel */
		int light = noise ? 5 : rs == RS_REC ? 6 + i * 10 / (BARS - 1) : 6;
		uint16_t bar = g_mix(T->bg, noise ? T->text : T->accent, light), end = loud < LOUD || noise ? bar : g_mix(T->bg, T->rec, light);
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
}

/* What was heard in the last three seconds, which is the level as well, and the marks in it */
static void wave(void)
{
	if (clean)
		bars(1);
	bars(0);
	for (int i = 0; i < BARS; i++) {
		if (!(flags >> (BARS - 1 - i) & 1))
			continue;
		g_alpha = 9;
		g_rect(i * 3, FLAG_Y, 1, FLAG_H, T->text);
		g_alpha = 16;
		flag_sign(i * 3, FLAG_Y, 0, T->text);
	}
}

static uint32_t ends;     /* so many bytes had room as it began; 0: nobody knows */
static uint8_t left = 99; /* minutes of them that are left, if they are few */
static uint32_t shown;    /* minutes that the line below the wave tells of, or 60 for each hour from two on; 0 too if nobody knows */

/* 1 = one of the numbers is another one now. By what is written, not by the time: a pause as MP3 takes more in the player than its seconds say */
static int look_ahead(void)
{
	uint32_t was = left, told_of = shown, has = rec_bytes(), n = ends > has ? (ends - has) / REC_BYTES(kbps) : 0;
	left = ends && n < 600 ? (uint8_t)(n / 60) : 99;
	shown = n < 7200 ? n / 60 : n / 3600 * 60;
	return left != was || shown != told_of;
}

/* One quiet line: what kind of file it becomes, and for how long there is room */
static void room_left(void)
{
	char b[TR_ROOM];
	const char *is = kbps ? "MP3" : "WAV";
	if (!g_hit(ROOM_Y, 16))
		return;
	g_text(&f_body, 5, ROOM_Y, is, T->dim);
	if (!ends || (rs == RS_REC && left < 99)) /* or the title says it */
		return;
	tr_num(b, shown < 120 ? "_ min left" : "_ hours left", shown < 120 ? shown : shown / 60);
	const char *says = shown ? b : "Nearly full";
	FIT(&f_body, says, 123 - 36);
	g_text(&f_body, 123 - g_width(&f_body, says), ROOM_Y, says, T->dim);
}

/* A red light that swells and fades once a second, and what is being recorded, or in the last ten minutes how long it can go on. Beside many signs
 * at the right there is only room for its number, or for the sign of a pause. */
static void headline(void)
{
	int runs = rs == RS_REC, right = ui_status(0, 0), k = (int)(heard % 16);
	if (!right || !g_hit(0, HDR_H))
		return;
	uint16_t red = g_mix(T->bg, ui_rec(), !runs ? 6 : k < 8 ? 16 - k : k);
	if (runs)
		g_lit(7, 6, 7, 7, 3, red, 1);
	g_rrect(7, 6, 7, 7, 3, red);
	char b[TR_ROOM];
	const char *says = runs ? title : "Paused";
	if (runs && left < 99) {
		tr_num(b, "_ min left", left);
		says = left ? b : "Nearly full";
	}
	int fits = g_width(&f_body, says) <= right - 18;
	char number[12];
	num_str(number, (uint32_t)fnum);
	if (runs || fits)
		ui_text(&f_body, 18, 2, right - 18, fits ? says : number, runs ? T->text : T->dim, 0);
	else
		g_icon(&k_pause, 18, 5, T->dim);
}

/* It has ended by itself: why, what has become of it, what is lost, and what to do. */
static void ended(void)
{
	char b[TR_ROOM], t[12];
	uint32_t safe = rec_kept_secs(); /* f_sync() was done with that: so much can be played, wherever its card is now */
	int all = rec_finalized() && rec_bytes(); /* finalize() really wrote the header, synced and closed, and there is anything in it */
	int lost = !all && safe && secs > safe;
	ui_center(2, &f_body, fnum ? "Recording stopped" : "Recorder", T->dim);
	g_large(err_sign, 40, 23, 48, T->rec);
	ui_center(76, &f_bold, err_title, T->rec);
	if (!fnum) {
		ui_center(92, &f_bold, "recordings", T->rec);
	} else {
		const char *safe_is = "Memo not saved";
		time_str(t, safe);
		if (all || safe)
			tr_put(b, all ? "_ is saved" : "Saved up to _", all ? title : t), safe_is = b;
		ui_center(lost ? 91 : 97, &f_body, safe_is, T->text);
	}
	if (lost) {
		tr_num(b, secs - safe > 1 ? "The last _ s are lost" : "The last _ s is lost", secs - safe);
		ui_center(107, &f_body, b, T->dim);
	}
	ui_center(lost ? 123 : 115, &f_body, all && rec_missing() ? "Parts are missing" : err_hint, T->dim); /* it was too slow as well */
	ui_button(3, KEY_Y, &k_back, "Back");
}

static void scene(void)
{
	char b[TR_ROOM];
	int runs = rs == RS_REC;
	g_grad(T->bg, T->bg2);
	if (rs != RS_FULL) {
		headline();
		if (g_hit(TIME_Y, TIME_H)) {
			time_str(b, secs);
			neon_figures(b, 64, TIME_Y + TIME_H / 2, 32, 112, runs ? T->text : T->dim, runs ? 5 : 0);
		}
		if (g_hit(FLAG_Y, FLAG_H))
			wave();
		room_left();
		ui_button(54, KEY_Y, runs ? &k_pause : 0, 0); /* first of all, because it shines when it is red */
		FIT(&f_body, "Save", 29);
		ui_button(3, KEY_Y, &k_back, "Save");
		if (g_width(&f_body, "Mark") <= 32)
			ui_button(-3, KEY_Y, &k_menu, "Mark");
		else
			flag_sign(ui_button(-3, KEY_Y, &k_menu, 0) - 28, KEY_Y + 3, 12, T->text);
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
	int other = secs != was && look_ahead();
	if (dark) /* recapp_redraw() comes when it is on again */
		return;
	gfx_box(scene, 0, 0, 20, HDR_H);
	show_wave();
	if (secs != was)
		gfx_paint(scene, TIME_Y, TIME_H);
	if (other) {
		gfx_paint(scene, 0, HDR_H);
		gfx_paint(scene, ROOM_Y, 16);
	}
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

/* It has ended, and its list is next. An alarm comes first, and leads there as well (shell/programs.c). What it has cut short goes on afterwards:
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
	if (!ringing)
		app_say("Saving..."); /* a slow card may need seconds for what waits */
	rec_stop();
	/* That it is saved is only said when the engine has confirmed header, sync and close. */
	if (rec_error() || !rec_finalized()) {
		fail_to_error(rec_error() ? rec_error() : REC_NOT_CLOSED);
		return 1;
	}
	over();
	if (!rec_secs()) { /* less than a second: nobody wanted that */
		app_page = 0;
		f_unlink(fpath);
		strcpy(strrchr(fpath, '.'), ".MRK");
		f_unlink(fpath);
	}
	if (!ringing)
		app_say(!app_page ? "Too short, not kept" : rec_missing() ? "Saved, parts missing" : rec_marks_lost() ? "Marks not saved" : place_said(own, "Saved"));
	return 0;
}

/* Everything up to the first sound. 0, a fault of recorder.h, or TOO_MANY: better none than one that is written over number 1 */
static REC_BEGINS int begin(void)
{
	fdir = place_dir();
	if (!fdir) /* gone in this moment */
		fdir = REC_DIR;
	own = store_of(fdir) == OWN;
	FRESULT made = f_mkdir(fdir); /* it may exist already */
	kbps = REC_KBPS;
	codec_lend();
	if (kbps && !load("NOCMP3ENCOD", codec_place + RADIO_PLACE, ENCODER_PLACE)) /* better as WAV than not at all */
		kbps = 0;
	clean = set.record & REC_FILTER && load("NOCQUIETCOD", codec_place, QUIET_PLACE);
	build_names();
	/* The list has done all this in advance, if there was time. Now only that is left that would keep its storage busy while the first
	 * words are spoken. */
	while (own && nand_due() && nand_tidy(1))
		;
	int room = place_room(fdir);
	ends = room < 0 ? 0 : room < (int)(REC_MAX_BYTES >> 10) ? (uint32_t)room << 10 : REC_MAX_BYTES; /* no file has more than 4 GB */
	if (!own) /* a card says itself when it is full */
		room = -1;
	DWORD at = place_find(fdir, (uint32_t *)(void *)shared_buf);
	if (!fnum)
		return TOO_MANY;
	if (made == FR_DENIED) /* no room for the folder */
		return REC_FULL;
	return rec_start(fpath, kbps, clean, room >= 0 && room < 4 << 20 ? (uint32_t)room << 10 : 0xffffffff, at);
}

/* What one storage refuses the other one may take */
static REC_BEGINS int begins(void)
{
	int e = begin();
	return e < REC_NOT_NOW && e != REC_NO_MIC && e != REC_MIC_LOST && place_else(fdir) ? begin() : e;
}

void recapp_open(void)
{
	ui_hush(); /* "Getting ready" is over when this is drawn */
#ifdef SIM
	void sim_must(int ok, const char *what);
	memset(strip, 0x5a, sizeof(strip));
	int e = begins(), same = 1;
	for (size_t i = 0; i < sizeof(strip) / 2; i++)
		same &= strip[i] == 0x5a5a;
	sim_must(same, "something is drawn where the beginning of a recording is");
#else
	int e = load("NOCRECO0APP", strip, sizeof(strip)) ? begins() : REC_NO_FILE;
#endif
	look_ahead();
	if (e)
		fail_to_error(e);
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
		if (rec_missing() && !told && !dark) {
			told = 1;
			app_say(own ? "Parts are missing" : "Slow card: parts lost");
		}
		if (r <= 0)
			return;
		rec_update();
	} else if (rs == RS_PAUSED && clock_ms() - looked > 500) {
		looked = clock_ms();
		rec_tidy();
		if (!own && !sd_here() && disk_again() != 1) { /* asked twice. It cannot go on, and that is said before somebody speaks into it */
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
	if (rs == RS_FULL) /* what was pressed before this could be read is no answer to it */
		return (k == KEY_BACK || k == KEY_PREV) && clock_ms() - failed_t > 700 ? over() : 1;
	if (k == KEY_BACK)
		return finish();
	if (k == KEY_PLAY && rs == RS_REC) {
		rs = RS_PAUSED;
		if (rec_pause(show)) { /* the card has stopped to take anything */
			fail_to_error(rec_error());
			return 1;
		}
		looked = clock_ms();
		if (secs != rec_secs()) {
			secs = rec_secs();
			gfx_paint(scene, TIME_Y, TIME_H);
		}
	} else if (k == KEY_PLAY) {
		if (rec_resume()) {
			app_say("Paused: try again"); /* what it has is safe, and the pause goes on */
			return 1;
		}
		ui_hush(); /* the try before may have said that */
		rs = RS_REC;
		show();
	} else if (k == KEY_MENU && !keys_again && !(flags & 4)) { /* there is none just here */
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
