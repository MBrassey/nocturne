/* The Recorder's list: what has been recorded on both storages, by the microphone and by the radio, the newest on top. Above them is a
 * disc with a microphone: Play begins a new recording there (recapp.c). The list is there beside whatever plays, also while one of these
 * does.
 *
 * Of each file only the date and the place in its folder are kept. The rest is read when its row comes into sight. So there may be
 * hundreds of them, and each is the file it was, whatever it is called. */
#include <string.h>
#include "alarm.h"
#include "app.h"
#include "bits.h"
#include "fs.h"
#include "glance.h"
#include "lists.h"
#include "filecount.h"
#include "place.h" /* diskio.h, library.h, nand.h */
#include "player.h"
#include "recapp.h"
#include "recorder.h"
#include "sd.h"
#include "settings.h"
#include "tapes.h"
#include "ui.h"

#define SIGHT 5         /* rows on the screen.. */
#define PITCH 21        /* ..each. The one that is highlighted has a second line: */
#define MORE 17
#define BESIDE 3        /* so many are there together with the disc */
#define TEXT_X 11
#define TIME_X 117      /* where the lengths end */
#define MOST 1300       /* all of its variables have to stay while one of them plays (app_aside()) */
#define SET_ONCE (46u << 25)        /* dates from 2026 on. Before that the clock was not set, and says nothing */
#define MEMO 0x80000000u

static int open(void), key(int k);
static void scene(void), tick(void), close(void);
APP_HEAD app_recorder = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 0 };

/* Date and time, and below them: MEMO, or 0 for one of the radio; the number (14 bits), the storage (1), the place in its folder / 32 */
static uint64_t list[MOST];
static int count, older;            /* how many; there are more than these */
static uint32_t same;               /* which one is to be highlighted, as THE() has it: 0 = none in particular */
static int at, top;                 /* the row that is highlighted (0: the disc), and the first in sight */
static uint32_t fresh, fresh_t;     /* the one that was saved a moment ago, as THE() has it, and when */
static uint8_t going;               /* it is deleted as soon as the song has let go of it */
static uint8_t over;                /* the page of what plays has been opened over the list */
static uint32_t ticked, alone;      /* when tick() was here last; when that page has gone by itself */
static uint32_t seen, today, card;  /* store_rev, the date and the card's sd_id when it was last looked for */
static int marked;                  /* marks of the one that is highlighted, -1 = not yet known */
static const char *fdir;            /* where a new one goes, 0 = nowhere */
static int own;                     /* in the player itself */
static int unready;                 /* steps until it can begin at once: 2 = all, 1 = the storage may have to be put in order, 3 = what is free is being counted */
static struct count tally;
static char space[24];              /* "48 hours free"; empty: not known */
static uint8_t full;                /* not a second */
static DIR dirs[STORES];
#define LINES (SIGHT + 2)           /* one more above and one below, that come and go while all moves */
static struct line { char name[84]; uint32_t sum, date, secs; uint8_t store, wide; } lines[LINES]; /* wide: stereo, so from the radio */
static int base;                    /* the first of these is row base */
#define LINE(i) (&lines[(i) - base])

static char *cp(char *p, const char *s)
{
	while (*s)
		*p++ = *s++;
	*p = 0;
	return p;
}

static const char *folder(int s) { return s == CARD ? REC_DIR : "1:" REC_DIR; }

/* ---------- looking for them ---------- */

/* the largest first */
static void sort(int n)
{
	for (int gap = n / 2; gap; gap /= 2)
		for (int i = gap; i < n; i++) {
			uint64_t v = list[i];
			int k = i;
			for (; k >= gap && list[k - gap] < v; k -= gap)
				list[k] = list[k - gap];
			list[k] = v;
		}
}

/* The newest on top. One without a date belongs behind the one that was made before it: that says its number, or its place. */
static void order(int n)
{
	uint32_t newest = 0, kind = 0;
	for (int i = 0; i < n; i++)
		list[i] = list[i] << 32 | list[i] >> 32;
	sort(n);
	for (int i = n; i--;) {
		uint32_t date = (uint32_t)list[i], what = (uint32_t)(list[i] >> 32);
		if ((what & MEMO) != kind)
			newest = 0;
		kind = what & MEMO;
		if (date >= SET_ONCE && date > newest)
			newest = date;
		list[i] = (uint64_t)(date < SET_ONCE ? newest : date) << 32 | what;
	}
	sort(n);
}

/* MEMO0012.WAV, or LECT0012.WAV as they were called once; -1 = another name */
static int number(const char *s)
{
	uint32_t w;
	int v = 0;
	memcpy(&w, s, 4);
	w &= 0xdfdfdfdf; /* in small letters it is one as well */
	if (w != 0x4f4d454d && w != 0x5443454c)
		return -1;
	for (int i = 4; i < 8; i++) {
		if (s[i] < '0' || s[i] > '9')
			return -1;
		v = v * 10 + s[i] - '0';
	}
	return v;
}

/* A card that has failed for a moment is still the one it was: it is started again, and its files stay open. */
static void card_again(void)
{
	if (!sd_here())
		disk_forget(CARD); /* player_fill() is not to use it meanwhile */
	disk_card();
}

/* All of both storages. An empty memo, or a header alone, is what is left of one that the power cut off in its first seconds: the next
 * recording takes it away. 0 = something could not be read, and that was not all. */
static int look(void)
{
	uint32_t from = 0; /* the newest of those that had no room */
	int n = 0, whole = 1;
	seen = store_rev;
	older = 0;
	for (int s = 0; s < STORES; s++) {
		DIR *d = &dirs[s];
		d->obj.fs = 0;
		if (!HAS(s))
			continue;
		FRESULT r = f_opendir(d, folder(s));
		while (r == FR_OK && (r = f_readdir(d, &fno)) == FR_OK && *fno.fname) {
			const char *dot = strrchr(fno.fname, '.');
			uint32_t place = f_place(d) / 32, date = (uint32_t)fno.fdate << 16 | fno.ftime;
			int v = number(fno.fname);
			wdt_feed();
			player_fill();
			if (!dot || !same_name(dot, ".WAV") || *fno.fname == '.' || (fno.fattrib & (AM_DIR | AM_HID | AM_SYS)) || place > 0xffff
			 || (v >= 0 && (!fno.fsize || fno.fsize == REC_HEAD)) || (date >= SET_ONCE && date < from))
				continue;
			if (n == MOST) { /* the older half has to go */
				order(n);
				n /= 2;
				from = (uint32_t)(list[n] >> 32);
				older = 1;
				if (date >= SET_ONCE && date < from)
					continue;
			}
			list[n++] = (uint64_t)date << 32 | (v < 0 ? 0 : MEMO | (uint32_t)v << 17) | (uint32_t)s << 16 | place;
			if (play_one && !count && !strcmp(fno.fname, play_name) && !strcmp(play_dir, folder(s))) /* it has just been opened, and this one plays */
				same = (uint32_t)list[n - 1];
		}
		whole &= r == FR_OK || r == FR_NO_PATH;
	}
	card = sd_id;
	order(n);
	count = n;
	return whole;
}

#define THE(i) ((uint32_t)list[(i) - 1]) /* what is in row i */
#define STORE(i) (THE(i) >> 16 & 1)

/* All about the one in row i is in fno again; 0 = it is not there any more. After a failure FatFs starts whatever card is in: only if
 * it is still the same one, its folder is opened once more. */
static int find(int i)
{
	int s = STORE(i);
	DIR *d = &dirs[s];
	for (int tries = 2; tries; tries--) {
		const FATFS *fs = d->obj.fs;
		int opened = fs && fs->fs_type && fs->id == d->obj.id;
		if (!opened && s == CARD && sd_id != card)
			break;
		if ((opened || f_opendir(d, folder(s)) == FR_OK) && f_goto(d, (THE(i) & 0xffff) * 32) == FR_OK && f_readdir(d, &fno) == FR_OK)
			return *fno.fname != 0;
		card_again();
	}
	return 0;
}

static int plays(const struct line *l) { return playing && !strcmp(play_dir, folder(l->store)) && name_sum(play_name, 32) == l->sum; }

static void read_line(int i)
{
	struct line *l = memset(LINE(i), 0, sizeof(*l));
	uint8_t h[44];
	UINT n = 0;
	FIL f;
	if (i < 1 || i > count || !find(i))
		return;
	pretty_name(l->name, sizeof(l->name), fno.fname);
	l->sum = name_sum(fno.fname, 32);
	l->date = (uint32_t)fno.fdate << 16 | fno.ftime;
	l->store = (uint8_t)STORE(i);
	if (f_found(&dirs[l->store], &f) && f_read(&f, h, sizeof(h), &n) == FR_OK && n == sizeof(h) && le32(h) == 0x46464952 /* RIFF */) {
		uint32_t rate = le32(h + 28), head = le32(h + 36) == 0x4b4e554a /* JUNK */ ? le32(h + 40) + 52 : 44;
		l->secs = rate && fno.fsize > head ? (uint32_t)(fno.fsize - head) / rate : 0;
		l->wide = h[22] > 1;
	}
	player_fill();
}

/* ---------- its marks: recapp.c writes them ---------- */

/* FatFs goes through a long folder, or the table for a long file, in one go. The song reads on meanwhile, but what it reads itself must
 * not lead here again. */
static int beside(const void *from, uint32_t sector)
{
	static int busy;
	static uint32_t fed;
	(void)sector;
	if (!from && !busy && clock_ms() - fed > 10) {
		busy = 1;
		wdt_feed();
		if (!tape_on) /* it would write in the midst of this */
			player_fill();
		busy = 0;
		fed = clock_ms();
	}
	return -1;
}

static int mark_at, mark_no; /* the one that was looked for: its second, -1 = there is none; and its number */

/* How many marks has the recording whose path is in `scratch`? Lines as "0:12:30 MARK 2"; anything else is left out. And which is the
 * next one from second `from` on, or for d < 0 the one before it? */
static int marks_of(int from, int d)
{
	char b[64], *dot = strrchr(scratch, '.');
	int n = 0, part = 0, secs = 0, colons = 0;
	UINT got;
	FIL f;
	mark_at = -1;
	if (!dot)
		return 0;
	strcpy(dot, ".MRK");
	disk_watch = beside;
	if (f_open(&f, scratch, FA_READ) == FR_OK) {
		for (int pieces = 0; pieces < 999 && f_read(&f, b, sizeof(b), &got) == FR_OK && got; pieces++) {
			for (UINT i = 0; i < got; i++) {
				uint32_t digit = (uint32_t)b[i] - '0';
				if (digit < 10 && part < 10000) { /* more than five digits are no time, and too much for an int in seconds */
					part = part * 10 + (int)digit;
				} else if (b[i] == ':' && colons < 2) {
					secs = (secs + part) * 60;
					part = 0;
					colons++;
				} else if (b[i] == '\n') {
					secs = part = colons = 0;
				} else {
					if (b[i] == ' ' && colons == 2) {
						n++;
						secs += part;
						if (d < 0 ? secs < from : secs > from && mark_at < 0) {
							mark_at = secs;
							mark_no = n;
						}
					}
					colons = 3; /* the rest of the line says nothing */
				}
			}
			wdt_feed();
			player_fill();
		}
		f_close(&f);
	}
	disk_watch = 0;
	return n;
}

/* ---------- on the screen ---------- */

/* Today 14:32, Yesterday 14:32, 29 Dec 14:32, 29 Dec 2025; nothing without a date */
static void when(char *b, uint32_t date)
{
	static const char month[][4] = { "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec" };
	uint32_t year = (date >> 25) + 80, m = ((date >> 21 & 15) + 11) % 12, day = date >> 16 & 31, ago = 99;
	int minute = (int)((date >> 11 & 31) * 60 + (date >> 5 & 63)) % 1440, half = set.clock & CLOCK_12H;
	*b = 0;
	if (date < SET_ONCE)
		return;
	if (today)
		ago = clock_days(today) - clock_days(DATE(year % 100, m + 1, day));
	if (!ago) {
		b = cp(b, "Today ");
	} else if (ago == 1 && !half) { /* with "pm" it is too long */
		b = cp(b, "Yesterday ");
	} else {
		num_str(b, day);
		b = cp(cp(cp(b + strlen(b), " "), month[m]), " ");
		if (!today || DATE_YEAR(today) != year % 100) {
			num_str(b, 1900 + year);
			return;
		}
	}
	clock_str(b, minute);
	if (half)
		cp(b + strlen(b), minute < 720 ? "am" : "pm");
}

/* Where all is, in pixels. When another row is highlighted all of it moves from one place to the next together. */
enum { RING, RADIUS,                /* the middle of the disc, or of the ring that it becomes */
	WORDS,                          /* how clearly the line below it is to be seen, up to 16 */
	FIRST,                          /* the first of all rows */
	LIGHT_X, LIGHT_Y, LIGHT_W, LIGHT_H, LIGHT_R, PLACES };
static short from[PLACES], to[PLACES];
static int glide, was_at;           /* 64ths of the way that are left; the row that was highlighted before */
#define BEGUN 36                    /* a quarter of the time is over with the first picture */
static uint32_t slide_t, span;      /* since when, and how long it takes */
enum { LIT, SOON, NO_CARD, LOCKED, FULL, RADIO };
static uint8_t unlit;               /* why the disc on the display has no light: no_light() */

static int between(int a, int b) { return b + (a - b) * glide / 64; }
static int spot(int k) { return between(from[k], to[k]); }

static void place(int ring, int radius, int words, int first) { to[RING] = (short)ring; to[RADIUS] = (short)radius; to[WORDS] = (short)words; to[FIRST] = (short)first; }
static void shine(int x, int y, int w, int h, int r)
{
	const short all[] = { (short)x, (short)y, (short)w, (short)h, (short)r };
	memcpy(&to[LIGHT_X], all, sizeof(all));
}

static int quiet(void) { return !playing && !sounding(); }

/* The disc has light if Play records now. SOON: get_ready() is at work, or in a moment. */
static int no_light(void)
{
	if (tape_on)
		return RADIO;
	if (!fdir)
		return HAS(CARD) ? LOCKED : NO_CARD;
	return full ? FULL : !at && own && unready && quiet() ? SOON : LIT;
}

/* On top there is the disc, and three rows below it. When the light leaves it for one of them it becomes a ring, and has to make room for
 * the day of that one and for what the buttons do. With the rows that follow it leaves at the top. A few recordings have room beside it.
 * Without any it has the page for itself. While nothing can be recorded it is a ring, too, and then fills with light from its middle. */
static void arrange(void)
{
	int few = count < BESIDE ? count : BESIDE, first, room, r;
	unlit = (uint8_t)no_light();
	if (!at) {
		first = LCD_H - (few ? few * PITCH : 15);
		room = first - 45;
		r = !few ? 44 : room > 72 ? 36 : room / 2;
		place(23 + room / 2, r, 16, first);
		if (unlit)
			r = 0;
		shine(64 - r, to[RING] - r, 2 * r, 2 * r, r);
		return;
	}
	if (at == 1 || count <= BESIDE) {
		int words = few < 2 ? 16 : 0;
		first = KEY_Y - MORE - few * PITCH;
		room = first - 22 - words;
		place(20 + room / 2, room > 52 ? 26 : room / 2, words, first);
	} else {
		first = HDR_H - (top - 1) * PITCH;
		place(first - 20, 19, 0, first);
	}
	shine(3, first + (at - 1) * PITCH, 122, PITCH + MORE - 2, 12);
}

/* Of a circle around the middle of the screen and y, r away from there, what lies below `top_y`: w wide. r and w are 16ths of a pixel */
static void circle(int y, int r, int w, int top_y, uint16_t c)
{
	int out = (r + w) / 16 + 1, left = 64 - out > g_x0 ? 64 - out : g_x0, right = 64 + out < g_x1 ? 64 + out : g_x1; /* the light may be smaller */
	for (int j = top_y; j < y + out; j++) {
		uint16_t *p = g_line(j);
		int v = (j - y) * 16 + 8;
		for (int i = left; p && i < right; i++) {
			int h = (i - 64) * 16 + 8, d = (int)g_root((float)(h * h + v * v)) - r;
			d = (d < 0 ? -d : d) - w / 2;
			if (d < 8)
				p[i] = g_mix(p[i], c, d < -8 ? 16 : 8 - d);
		}
	}
}

/* A microphone for a disc of radius r around y */
static void mic(int y, int r, uint16_t c)
{
	int s = r * 14 / 13, half = (s * 16 / 5 + 8) / 16, foot = (s * 8 / 5 + 8) / 16, low = y + s * 9 / 16; /* s: a unit in 16ths of a pixel; it is 18 high */
	g_rrect(64 - half, y - s * 9 / 16, 2 * half, s * 23 / 32, half, c);
	circle(y - s * 3 / 32, 6 * s, s * 8 / 5, y - s * 3 / 32, c);
	for (int i = 0; i < 2; i++) { /* its stem: two pixels, and beside them as much as is missing */
		g_rect(63 - i, y + s / 4, 2 + 2 * i, low - foot - y - s / 4, c);
		g_alpha = s * 4 / 5 - 16;
	}
	g_alpha = 16;
	g_rrect(64 - s / 4, low - foot, s / 4 * 2, foot, foot / 2, c);
}

static const char how[] = "Press Play to record";
static const char *const why[] = { 0, "Getting ready", "Insert an SD card", 0, "The card is full", "Radio is recording" };
static const char *const cure[] = { 0, 0, "Insert an SD card", "Try another card", "Delete some first", "Stop it in Radio" }; /* said when Play is pressed all the same */

/* What is missing, or for how long there is room. What is missing is as old as the list: a card that has just come in would be called a
 * locked one until it is read. */
static const char *below_disc(void)
{
	if (unlit)
		return unlit == FULL && own ? "The player is full" : unlit == LOCKED ? no_place() : why[unlit];
	return *space || !count || (unready > 1 && quiet()) ? space : how; /* it comes in a moment, or it stays unknown */
}

static void disc(int on)
{
	int y = spot(RING), r = spot(RADIUS), words = on ? 0 : spot(WORDS), can = unlit < NO_CARD, first = can && !count, low = y + r + (count ? 2 : 4);
	uint16_t c = can ? T->accent : T->dim;
	if (words && first) /* whoever has no recording yet is told how to make one */
		ui_center(low, &f_body, how, g_mix(T->bg, T->text, words));
	if (words)
		ui_center(low + 16 * first, &f_body, below_disc(), g_mix(T->bg, can ? T->dim : T->text, words));
	if ((on ? at : !at && !unlit) && !glide)
		return;
	if (!on)
		circle(y, r * 16 - 11, 22, y - r - 1, c);
	mic(y, r, on ? T->sel_text : c);
}

/* The flag that stood there while it was recorded; behind it their number, if there is room. From x to the left, but not beyond `end` */
static void flag(int x, int y, int end, uint16_t c)
{
	char b[8];
	num_str(b, (uint32_t)marked);
	int w = g_width(&f_body, b) + 1;
	if (x - w - 5 >= end)
		g_text(&f_body, (x -= w) + 1, y - 3, b, c);
	x -= 5;
	if (x < end)
		return;
	g_rect(x, y - 1, 1, 11, c);
	for (int j = 0; j < 5; j++)
		g_rect(x + 1, y - 1 + j, 4 - (j < 2 ? 2 - j : j - 2) * 3 / 2, 1, c);
}

static void row(int i, int on)
{
	const struct line *l = LINE(i);
	int chosen = i == at, w, runs, y = spot(FIRST) + (i - 1) * PITCH + between((was_at && i > was_at) * MORE, (at && i > at) * MORE);
	uint16_t bright = on ? T->sel_text : plays(l) ? T->accent : T->text, pale = on ? bright : T->dim; /* on the light nothing paler can be read */
	char b[24] = "";
	if (!g_hit(y, PITCH + MORE))
		return;
	if (l->secs)
		time_str(b, l->secs);
	w = g_width(&f_body, b);
	g_text(&f_body, TIME_X - w, y + 1 + chosen, b, pale);
	w = TIME_X - 4 - w - TEXT_X;
	runs = ui_text(chosen && g_width(&f_bold, l->name) <= w ? &f_bold : &f_body, TEXT_X, y + 1, w, l->name, bright, chosen);
	const struct icon *sign = plays(l) ? np_paused ? &s_pause : &s_play : l->wide ? &s_station : &s_mic;
	if (!chosen) {
		int end = TEXT_X + g_width(&f_body, l->name) + 5;
		if (sign != &s_mic && end + 12 <= TEXT_X + w) /* it is no memo, and there is room to say so */
			g_icon(sign, end, y + 3, plays(l) ? bright : pale);
		return;
	}
	ui_runs = runs ? y - 1 : 0;
	if (!on)
		return;
	when(b, l->date);
	const char *day = *b ? b : THE(i) == fresh ? "Just now" : l->store == OWN ? "In the player" : "On the SD card";
	int end = TIME_X, sounds = plays(l);
	g_text(&f_body, TEXT_X, y + 17, day, pale);
	if (sounds || marked < 1) {
		g_icon(sign, TIME_X - 10, y + 20, pale);
		end -= 14;
	}
	if (marked > 0)
		flag(end, y + 20, TEXT_X + g_width(&f_body, day) + 3, pale);
}

/* What is highlighted lies in light. All is drawn twice: beside it, and dark where the light is, also while that moves. */
static void scene(void)
{
	int x = spot(LIGHT_X), y = spot(LIGHT_Y), w = spot(LIGHT_W), h = spot(LIGHT_H), r = spot(LIGHT_R);
	ui_status(going ? "One moment" : "Recorder", T->dim);
	if (h < 8) /* of so little only a dark spot on the sign would be seen */
		w = 0;
	if (w)
		g_lit(x, y, w, h, r, T->sel, 1);
	g_only(0, HDR_H, LCD_W, (at ? KEY_Y : LCD_H) - HDR_H);
	for (int on = 0; on < (w ? 2 : 1); on++) {
		if (on) {
			g_only(0, 0, LCD_W, LCD_H);
			g_lit(x, y, w, h, r, T->sel, 0);
			g_only(x, y, w, h);
		}
		disc(on);
		for (int i = base ? base : 1; i < base + LINES && i <= count; i++)
			if (on || glide || i != at) /* else all of it is in the light */
				row(i, on);
	}
	g_only(0, 0, LCD_W, LCD_H);
	if (to[RING] < 0)
		scroll_bar(top - 1, SIGHT, count);
	if (!at || !g_hit(KEY_Y, LCD_H))
		return;
	ui_button(3, KEY_Y, &k_play, plays(LINE(at)) ? "Show" : "Play");
	ui_button(-5, KEY_Y, &k_next, "Delete");
}

/* ---------- what can be done ---------- */

/* Where a new one goes: on the card, or without one that can be written in the player itself */
static void choose_place(void)
{
	fdir = rec_dir();
	own = fdir && store_of(fdir) == OWN;
	unready = fdir ? 2 : 0;
	space[0] = full = 0;
}

static const char *root(void) { return own ? "1:/" : "/"; }

/* For how long there is room; left out when the storage does not know it. */
static void find_space(void)
{
	int64_t n = place_room(root());
	if (n < 0)
		return;
	uint32_t min = (uint32_t)(n >> 10) / (REC_RATE * 2 * 60 / 1024 + 1);
	num_str(space, min < 120 ? min : min / 60);
	cp(space + strlen(space), min < 120 ? " min free" : " hours free");
	if (!min)
		cp(space, "Less than 1 min free");
	full = n < REC_HEAD + REC_RATE * 2;
}

/* What takes its time is done in advance: while it records there is none. A step of it takes up to two seconds. Play does not wait for
 * all of it: recapp.c does what is left and cannot wait. */
static void get_ready(void)
{
	uint32_t t = clock_ms();
	if (unready == 3) { /* the display goes on meanwhile */
		while (unready && clock_ms() - t < 12)
			if (tally.at == tally.end || !count_on(&store_fs[CARD], &tally)) {
				find_space();
				unready = 0;
			}
	} else if (unready == 2) {
		DIR d;
		find_space();
		DWORD begin = place_find(root(), (uint32_t *)(void *)shared_buf);
		if (begin > 10 && f_opendir(&d, root()) == FR_OK) /* recapp.c looks from there on, and finds it at once */
			d.obj.fs->last_clst = begin - 8;
		unready = own;
		if (!own && !*space) {
			count_begin(&store_fs[CARD], &tally);
			unready = 3;
		}
	} else {
		unready = nand_tidy(1);
	}
}

/* Row i is highlighted. What is to be seen then is read, unless it is there already; anew: all of it */
static void go_to(int i, int anew)
{
	short old[PLACES];
	int d = base, start = at < 2;
	for (int k = 0; k < PLACES; k++)
		old[k] = (short)spot(k);
	was_at = at;
	at = i > count ? count : i;
	if (at < 2 || count <= BESIDE)
		top = 1;
	else if (at < top || at >= top + SIGHT)
		top = at < top ? at : at - SIGHT + 1;
	if (top > 1 && top > count + 1 - SIGHT)
		top = count + 1 > SIGHT ? count + 1 - SIGHT : 1;
	base = top - 1;
	d = anew ? LINES : base - d;
	if (d > 0 && d < LINES)
		memmove(lines, lines + d, (size_t)(LINES - d) * sizeof(*lines));
	if (d < 0 && d > -LINES)
		memmove(lines - d, lines, (size_t)(LINES + d) * sizeof(*lines));
	for (int k = 0; k < LINES; k++)
		if (d > 0 ? k >= LINES - d : k < -d)
			read_line(base + k);
	marked = -1;
	ui_scroll = 0;
	arrange();
	memcpy(from, old, sizeof(from));
	glide = d > 1 || d < -1 ? 0 : BEGUN;
	span = start || at < 2 ? 160 : 80;
	slide_t = clock_ms() - span / 4;
}

static void draw_list(void) { app_draw(0, LCD_H); }

/* What there is, once more. The same one stays highlighted; or, if it is gone, the one that has its place now. */
static void afresh(void)
{
	going = 0;
	same = at ? THE(at) : 0;
	choose_place();
	if (!look()) {
		card_again();
		if (!look())
			look(); /* now FatFs reads the file system again, and forgets what it could not write */
	}
	const FATFS *fs = dirs[OWN].obj.fs;
	if (fdir && (!own || (fs && fs->free_clst <= fs->n_fatent - 2))) /* else that takes its time */
		find_space();
	for (int i = 1; same && i <= count; i++)
		if (THE(i) == same)
			at = i;
	go_to(at, 1);
}

static int open(void)
{
	today = clock_now() < 0 ? 0 : REG(CLOCK_DATE);
	afresh();
	if (app_page == PAGE_SAVED) { /* it has the highest number, and nobody knows what the clock said before */
		int newest = 0;
		for (int i = 1; i <= count; i++)
			if (THE(i) & MEMO && (!newest || THE(i) > THE(newest)))
				newest = i;
		fresh = newest ? THE(newest) : 0;
		fresh_t = clock_ms();
		go_to(newest, 1);
	} else if (play_one && at) { /* it plays, or is to go on: main.c shows which one of how many it is */
		np_idx = at - 1;
		np_total = count;
	}
	app_page = 0;
	return 1;
}

/* From where to where the light goes, with its glow: the same as all that moves, as long as the rows stay where they are */
static void draw_moving(void)
{
	int a = from[LIGHT_Y], b = to[LIGHT_Y], top_y = a < b ? a : b, low = a + from[LIGHT_H] > b + to[LIGHT_H] ? a + from[LIGHT_H] : b + to[LIGHT_H];
	if (from[FIRST] != to[FIRST] || from[RING] != to[RING])
		app_draw(HDR_H - GLOW, LCD_H);
	else
		app_draw(top_y - GLOW, low - top_y + 2 + 2 * GLOW);
}

/* M and Down; held, further and further, up to the end. Only a new press goes around it. */
static void step(int k)
{
	static int last, times;
	static uint32_t done;
	int d = k == KEY_MENU ? -1 : 1, to_row;
	times = k == last && clock_ms() - done < 160 ? times + 1 : 0;
	last = k;
	to_row = at + d * (1 + times / 8);
	if (to_row < 0 || to_row > count)
		to_row = (to_row < 0) == !times ? count : 0;
	if (to_row != at) {
		go_to(to_row, 0);
		app_draw(HDR_H - GLOW, LCD_H);
		if (at == count && older)
			app_say("Older ones: in Files");
	}
	done = clock_ms();
}

/* The song that was the last one before any of these. It is that again when they have ended, so that a long book goes on where it was.
 * cut: as cut_song. Where the radio had to end, that is what somebody may want to go on with. */
static struct { char dir[256], name[256], list[256]; uint32_t pos, secs; int idx, cut; } before; /* idx: its place in the playlist */

static void remember(void)
{
	if ((!playing && sounding()) || cut_song > 1)
		before.cut = 2;
	if (!strcmp(play_dir, folder(CARD)) || !strcmp(play_dir, folder(OWN)))
		return;
	strcpy(before.dir, play_dir);
	strcpy(before.name, play_name);
	strcpy(before.list, play_list);
	before.pos = set.pos;
	before.secs = set.secs;
	before.idx = np_idx;
	if (before.cut < 2)
		before.cut = playing | cut_song;
}

static void close(void)
{
	if (playing || (ringing & THEN_SOUND)) /* one of these is to go on */
		return;
	if (*before.name || before.cut)
		cut_song = before.cut;
	if (!*before.name)
		return;
	strcpy(play_dir, before.dir);
	strcpy(play_name, before.name);
	strcpy(play_list, before.list);
	set.pos = before.pos;
	set.secs = before.secs;
	np_idx = before.idx;
	play_one = 0;
	settings_save();
}

/* Plays the one in row `at`. In Now playing Back leads here again. */
static void play(void)
{
	if (!find(at)) {
		store_rev++; /* tick() looks again */
		return;
	}
	const char *dir = folder(STORE(at));
	remember();
	play_request(dir, fno.fname, 0, 0);
	play_one = 1;
	np_idx = at - 1; /* "1 / 9" is its place in this list */
	np_total = count;
	path_join(scratch, dir, fno.fname);
	if (marks_of(0, 0))
		app_say("\ue003 Next mark");
}

/* Next and Prev while it plays: from mark to mark, and beyond them to the next one of the list. 0 = as with any song */
static int leap(int d)
{
	int now = (int)player_secs;
	char b[16];
	if (strcmp(play_dir, folder(CARD)) && strcmp(play_dir, folder(OWN)))
		return 0; /* a song from elsewhere, whose path may also be too long for `scratch` */
	path_join(scratch, play_dir, play_name);
	int n = marks_of(d < 0 ? now - 2 : now, d);
	if (mark_at >= 0 || (d < 0 && now > 2)) {
		player_seek((mark_at < 0 ? 0 : mark_at) - now);
		if (mark_at >= 0)
			num_str(cp(b, "Mark "), (uint32_t)mark_no);
		if (n)
			app_say(mark_at < 0 ? "Beginning" : b);
		return 1;
	}
	if (seen != store_rev || !at || !plays(LINE(at)))
		return 0;
	go_to(at + d < 1 ? count : at + d > count ? 1 : at + d, 0);
	glide = 0; /* nobody sees the list now. The next step would begin halfway, and the row below the light be drawn only in part */
	play();
	return 1;
}

/* Why nothing can be deleted where the one in row `at` is; 0 = it can */
static const char *stuck(void)
{
	return can_write(STORE(at)) ? 0 : STORE(at) == CARD ? no_place() : "Needs a computer"; /* as Files says it */
}

/* It plays, or something else from the player itself, which may take two seconds for a write: then the sound ends first */
static int in_the_way(void) { return playing && (STORE(at) == OWN || plays(LINE(at))); }

static int asked; /* the row that the question is about */

/* Only that one, even if somebody else has changed the card meanwhile, or the headphones have chosen another one */
static void erase(void)
{
	int ok = 0;
	if (at == asked && find(at) && name_sum(fno.fname, 32) == LINE(at)->sum) {
		const char *dir = folder(STORE(at));
		int last = !strcmp(play_name, fno.fname) && !strcmp(play_dir, dir);
		path_join(scratch, dir, fno.fname);
		disk_watch = beside;
		ok = f_unlink(scratch) == FR_OK;
		if (ok) {
			strcpy(strrchr(scratch, '.'), ".MRK");
			f_unlink(scratch);
		} else { /* what FatFs still wants to write is worth nothing now, but it would try that first, each time */
			FATFS *fs = dirs[STORE(at)].obj.fs;
			fs->wflag = 0;
			fs->winsect = (LBA_t)0 - 1;
		}
		disk_watch = 0;
		if (ok && last) {
			*play_name = 0;
			cut_song = 0;
		}
	}
	app_say(ok ? "Deleted" : "Can't delete it");
	store_rev++; /* others have lists of them, too */
	afresh();
}

/* The one question before anything is deleted */
static void ask(void)
{
	static char day[24];
	const struct line *l = LINE(at);
	asked = at;
	when(day, l->date);
	app_ask(l->wide ? &i_radio : &i_mic, l->name, *day ? day : 0, 0);
}

static int key(int k)
{
	if (k == KEY_FWD || k == KEY_RWD) /* main.c: Next or Prev in Now playing. One that was held to the end of a memo means nothing here */
		return !playing || leap(k == KEY_FWD ? 1 : -1);
	if (k == KEY_YES && in_the_way()) {
		going = 1;
		app_alone(-1);
	} else if (k == KEY_YES) {
		erase();
	}
	if (going || k == KEY_YES)
		return 1;
	if (clock_ms() - alone < 500) /* this was still for the page of the memo that has just ended: Back would lead out of here, Next ask whether to delete it */
		return 1;
	if (k == KEY_MENU || k == KEY_DOWN) {
		step(k);
	} else if (k == KEY_PLAY && at) {
		over = !tape_on; /* else it is only asked whether the radio's recording is to end */
		if (plays(LINE(at)))
			song_view();
		else
			play();
	} else if (k == KEY_NEXT && at && tape_on) {
		app_say(why[RADIO]);
	} else if (k == KEY_PLAY && unlit >= NO_CARD) {
		app_say(cure[unlit]);
	} else if (k == KEY_PLAY) {
		if (own && unready) /* it may take a second or two */
			app_say("Getting ready");
		app_alone(APP_MIC);
	} else if (k == KEY_NEXT && at && stuck()) {
		app_say(stuck());
	} else if (k == KEY_NEXT && at) {
		ask();
	}
	return k != KEY_BACK && k != KEY_PREV;
}

static void tick(void)
{
	uint32_t ms = clock_ms(), day = clock_now() < 0 ? 0 : REG(CLOCK_DATE);
	if (ms - ticked > 300) { /* something lay over the list */
		if (over && !playing)
			alone = ms;
		over = 0;
	}
	ticked = ms;
	if (!at && unlit < NO_CARD) /* where Play records, a slow press does so, too, and does not lead to the music */
		keys_hold = 0;
	if (fresh && ms - fresh_t > 300000) {
		fresh = 0;
		draw_list();
	}
	if (going) {
		if (!in_the_way()) {
			erase();
			draw_list();
		}
	} else if (seen != store_rev || day != today || (unlit == RADIO && !tape_on)) { /* another card, midnight, or the length of what the radio has recorded */
		int was = at, before = unlit;
		today = day;
		afresh();
		if (!was && !at && before != unlit) /* the disc gets its light, or loses it */
			glide = BEGUN;
		draw_list();
	} else if (glide) {
		int rest = ms - slide_t < span ? (int)(span - (ms - slide_t)) : 0;
		rest = rest * rest * 64 / (int)(span * span);
		if (rest != glide) {
			glide = rest;
			draw_moving();
		}
	} else if (unlit != no_light()) {
		go_to(at, 0);
		app_draw(HDR_H - GLOW, LCD_H);
	} else if (ms - hand_t > 400) {
		if (at && marked < 0 && find(at)) {
			path_join(scratch, folder(STORE(at)), fno.fname);
			marked = marks_of(0, 0);
			app_draw(to[LIGHT_Y] + MORE, MORE);
		} else if (!at && unready && quiet() && glance_begins()) {
			feed_also = glance;
			get_ready();
			feed_also = 0;
			if (unready != 3)
				app_draw(to[RING] + to[RADIUS], count ? PITCH : 2 * PITCH);
		}
	}
}
