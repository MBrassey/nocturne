/* Videos: AMV, and AVI with JPEG pictures. See app.h.
 *
 * The sound is the clock. It is decoded from memory whenever something waits (pump()), as player_pump() does it for songs, and
 * the pictures follow it: one that would come too late is left out. The file is read in avi.h. The pictures are drawn by mjpeg.c,
 * straight into the strips that go to the display; on the way each strip gets its part of what lies over the picture. */
#include <string.h>
#include "app.h"
#include "ui.h"
#include "keys.h"
#include "library.h"
#include "player.h"
#include "guard.h"
#include "settings.h"
#include "nand.h"
#include "alarm.h"
#include "bt.h"
#include "mjpeg.h"
#include "turned.h"
#include "avi.h"

enum { NO_FILM, PAUSED, WINDING, PLAYING };
static int state;
static uint32_t at_ms;    /* where the film stands while it does not play */
static int goes_on;       /* it did before the winding began, or the power menu came */
static uint32_t wound;    /* when one of these keys came last */
static int runs;          /* how often a held one has repeated */
static uint32_t until;    /* the keys of the film were used: what lies over the picture stays until then */
static uint32_t again;    /* it went on where it was left: until then Prev goes to its beginning */
static uint32_t lit;      /* the brightness was changed */
static int view;          /* turned, with the buttons to the right or to the left; or upright (turned.h) */
static int by_hand;       /* it was chosen in the menu, and stays so */

/* ---- the sound on its way ---- */
static uint32_t begin[PIECES]; /* the first sample of each piece */
static int filled;             /* the piece to be filled next */
static int silent;             /* pieces since the end of the sound */
static const uint8_t *heard;   /* the output was here: at the beginning of a piece, or after a pause somewhere in it.. */
static uint32_t from, since;   /* ..that is this sample, and this was the time */

static int16_t *piece(int i)
{
	return (int16_t *)(void *)(i < SHARED_BUF / AUDIO_BYTES ? shared_buf + i * AUDIO_BYTES : more_buf + i * AUDIO_BYTES - SHARED_BUF);
}

/* Run by everything that waits. Adds to the queue only while there is room, so that it never waits itself. */
static void pump(void)
{
	static int busy;
	if (bt_state == BT_CONNECTED) /* they may have come in the middle of a picture, before tick() has seen it: from now on it is all for them */
		guard_quiet();
	while (state == PLAYING && !busy) {
		uint32_t n, whole, in = 0;
		const uint8_t *p = audio_playing(&n);
		int i = 0;
		while (i < PIECES && (in = (uint32_t)(p - (uint8_t *)piece(i))) >= AUDIO_BYTES)
			i++;
		int waits = i < PIECES ? (filled - i + PIECES) % PIECES : 0;
		if (p != heard) {
			heard = p;
			from = waits ? begin[i] + in / 4 : made;
			since = clock_ms();
		} else if (waits && clock_ms() - since > 1000) { /* the output is stuck */
			since = clock_ms();
			audio_resume(film.out);
		}
		if (waits > PIECES - 2 || (waits > 1 && !no_more && put - taken < A_PIECE))
			return;
		int16_t *to = piece(filled);
		n = whole = (uint32_t)decode(to);
		if (n <= PIECE - 8 && (no_more || (n < film.out / 100 && (n || far)))) { /* so short that it would be over, and heard again, before the next look */
			memset(to + 2 * n, 0, 4 * (PIECE - n));
			whole = PIECE;
			silent += no_more && !n;
			if (no_more || far) /* the film's time goes on without sound */
				n = PIECE, gone = 1;
		}
		if (!whole)
			return;
		busy = 1;
		begin[filled] = made;
		made += n;
		filled = (filled + 1) % PIECES;
		audio_queue(to, whole * 4);
		busy = 0;
	}
}

#define BT_LATE 180 /* so long the sound takes to the ear, by Bluetooth */
static uint32_t now(void)
{
	if (state != PLAYING)
		return at_ms;
	uint32_t t = ratio(from, 1000, film.hz) + clock_ms() - since, end = ratio(made, 1000, film.hz);
	uint32_t late = bt_state == BT_CONNECTED ? BT_LATE : 0;
	t = t < end ? t : end;
	return t > late ? t - late : 0;
}

static void play(void)
{
	guard_settle();
	app_awake();
	audio_resume(film.out);
	heard = 0;
	state = PLAYING;
	pump();
}

static char *path(void) /* scratch has not enough room for the longest */
{
	path_join((char *)strip, file_dir, file_name);
	return (char *)strip;
}

/* Opens the film's file, for all who read it. Once its size is known, one of another size is not it: the card has been exchanged. */
static int load_file(void)
{
	failed = f_open(&file[0], path(), FA_READ) != FR_OK;
	uint32_t size = f_size(&file[0]) > 0xfffff000 ? 0xfffff000 : (uint32_t)f_size(&file[0]);
	if (!film.size)
		film.size = size;
	failed |= size != film.size;
	file[1] = file[2] = file[0];
	held = listed = 0;
	block_at = 1;
	memset(mark, 0, sizeof(mark));
	return !failed;
}

/* Something could not be read or written. As long as FatFs has a sector that it could not write, it can't read either: the storage
 * begins anew. */
static int load_again(void)
{
	disk_forget(store_of(file_dir));
	return load_file();
}

/* ---- where films were left ---- */
struct places places EXTRA;
static uint32_t id;       /* of the film */
static uint32_t saved;    /* when that was */
static int unsaved;       /* it can't be written: not tried again */
static uint32_t rested;   /* 0, or since when the film rests, and the place where is not saved yet */

/* Next time the film goes on from here; from its beginning, if there is nothing there. */
WITH_FILM static void remember(struct spot at)
{
	FIL f;
	UINT n;
	FRESULT r;
	int i = 0;
	if (places_rev != store_rev || unread) /* another card, which knows other films; or once more */
		places_read();
	while (i < FILMS - 1 && places.of[i].film != id)
		i++;
	places.unwritten += (uint32_t)i >= places.unwritten;
	memmove(places.of + 1, places.of, (uint32_t)i * sizeof(places.of[0]));
	places.of[0].film = id;
	places.of[0].at = at;
	places.turn++;
	if (view < 2 && (clock_ms() - saved > 20000 || (unsigned)lies_now() < 2)) /* whoever has watched for so long knows how to hold it */
		places.how |= TURNED;
	saved = clock_ms();
	struct places *all = (void *)strip;
	*all = places;
	all->sum = places_sum(all);
	path_join((char *)(all + 1), file_dir, file_name);
	const char *path = unsaved | unread ? 0 : own_file(PLACES_FILE); /* what a file knows is not replaced before it was read */
	if (!path || !can_write(store_of(path)))
		return;
	if ((r = f_open(&f, path, FA_WRITE | FA_OPEN_ALWAYS)) == FR_OK) {
		if ((r = f_lseek(&f, places.turn % 2 * SECTOR)) == FR_OK)
			r = f_write(&f, strip, SECTOR, &n);
		r |= f_close(&f);
	}
	if (r != FR_OK) {
		unsaved = 1;
		load_again();
	} else if (n == SECTOR) {
		places.unwritten = 0;
	}
}

/* ---- pictures ---- */
static uint32_t shown, shown_size; /* the one on the display, in the file */
static uint32_t chosen, drawn;     /* when that was decided, and when drawing it began */
static uint32_t early;             /* so many ms before its time a picture is chosen, for that to be in the middle of the drawing */
static int drawing;                /* it is on its way there */
static int fresh;                  /* it is still to be drawn */
static uint32_t ahead;             /* when there was time left before a picture */
static int over;                   /* there are no more */
static int all;                    /* what is around the picture is to be drawn, too */
static int fade;                   /* how much is to be seen of what lies over it: 0 to 16 */

static void safe(void)
{
	uint32_t end = shown + shown_size - begins;
	mjpeg.safe = mem + (end <= held ? end : held > BLOCK_MOST ? held - BLOCK_MOST : 0);
}

void film_more(void)
{
	uint32_t at = begins + (uint32_t)(mjpeg.p - mem), end = shown + shown_size;
	hear();
	if (at < end && !failed) {
		mjpeg.p = window(PICTURE, at, WINDOW);
		safe();
		if (mjpeg.p <= mjpeg.safe)
			return;
	}
	mjpeg.over++;
	mjpeg.p = mjpeg.safe = mem + WINDOW;
}

/* What lies over the picture is drawn as a page that is as large as the display held this way: for each pixel how much of it is
 * to be seen, 0 to 7, and 8 more for the brighter of the two colours. Usually there are only some lines at its top and its bottom;
 * for the menu there are all of them, in the memory of the sound, which rests meanwhile. */
#define TOP 20
#define LOW 24
#define LOW_AT(high) ((high) - 28)
static uint8_t mask[TOP + LOW][LCD_H / 2];
#define PAGE ((uint8_t (*)[LCD_H / 2])(void *)shared_buf)
_Static_assert(LCD_H * sizeof(mask[0]) <= SHARED_BUF, "size");
static int menu; /* it is on show */
static int sel;

/* The page's line v, or 0 */
static uint8_t *page_line(int v, int high)
{
	if (menu)
		return PAGE[v];
	return v < TOP ? mask[v] : v >= LOW_AT(high) && v < LOW_AT(high) + LOW ? mask[TOP + v - LOW_AT(high)] : 0;
}

/* The menu is a list as everywhere. Held sideways it has not quite enough room for five rows: they lie a little closer then. */
enum { M_TURN, M_WHOLE, M_LIGHT, M_BEGIN, M_DELETE, M_FULL };
#define ROW_Y(i) (ROW_Y0 + (view < 2 && entries() > 4 ? ROW_H - 2 : ROW_H) * (i))
static int entries(void);
#define HIGH (ROW_H - 2)
static int chosen_y; /* where its chosen row is in the page; far below, if there is none */

#ifdef SIM
void sim_work(unsigned us); /* what takes the player time takes the simulator's clock some, too: as counted there, at two cycles for each instruction */
#define SPENT(cycles) sim_work((unsigned)(cycles) / 96)
#else
#define SPENT(cycles) (void)0
#endif

/* Two loops over the pixels of a line of the page, which are `next` apart in the strip. With a name and the times on show there are
 * 75 such lines for each picture, and there may be 30 pictures a second. This takes 5 ms for each; g_mix() for every pixel took 14. */
#define QUICK __attribute__((noinline, optimize("O2")))
#define APART 0x07e0f81fu /* the three parts of a color with room between them: all are multiplied at once, as in g_mix() */

/* k/32 of this color over them */
QUICK static void cover(uint16_t *p, const uint16_t *end, int next, uint32_t color, uint32_t k)
{
	uint32_t rest = 32 - k;
	color = ((color | color << 16) & APART) * k;
	for (; p != end; p += next) {
		uint32_t c = (((*p | (uint32_t)*p << 16) & APART) * rest + color) >> 5 & APART;
		*p = (uint16_t)(c | c >> 16);
	}
}

/* color: for what is in the mask, and for what is brighter there. step: 1, or -1 if the line begins at its right end */
QUICK static void letters(uint16_t *p, const uint16_t *end, int next, const uint8_t *row, int u, int step, const uint16_t *color)
{
	for (; p != end; p += next, u += step) {
		int m = row[u >> 1] >> (u & 1) * 4 & 15;
		if (m)
			*p = g_mix(*p, color[m >> 3], ((m & 7) + 1) * fade / 8);
	}
}

/* The light of the chosen row on a pixel of the page, as g_lit() has it: the film's strips are not those of gfx.h, and may be turned */
WITH_FILM static void in_light(uint16_t *c, int u, int v, int wide)
{
	int at = v - chosen_y, step = at < 0 ? 0 : at < HIGH ? at * 64 / HIGH : 63, r = HIGH / 2, odd = u & 1, line = v & 1;
	int p = 2 * (u < wide / 2 ? 3 + r - u : u - wide + 4 + r) - 1, q = 2 * (at < r ? r - at : at - r) - 1; /* twice the distance from the middle of a round corner */
	p = p > 0 ? p : 0, q = q > 0 ? q : 0;
	int d = (int)(g_root((float)(p * p + q * q)) * 8) - 16 * r, glow = (22 + ((8 - d) * 9 >> 5)) * fade / 16; /* 16ths of a pixel outside the edge; 64ths */
	uint16_t glass = g_shade(T->sel, (step >> 2) + ((line ? 3 - 2 * odd : 2 * odd) < (step & 3)));
	if (d > -8 && glow > 0)
		cover(c, c + 1, 1, glass, (uint32_t)(glow + (odd ^ line)) >> 1);
	if (d < 8)
		*c = g_mix(*c, glass, (d > -8 ? 8 - d : 16) * fade / 16);
}

static void lie_over(int x, int y, int w, int h)
{
	int turned = view < 2, n = turned ? w : h, high = turned ? LCD_W : LCD_H, wide = LCD_W + LCD_H - high;
	int next = turned ? w : 1, step = view == 1 ? -1 : 1, u = view == 1 ? LCD_H - 1 - y : turned ? y : x;
	uint16_t under = T->bg, pale = T->text;
	if (!menu && on_paper()) /* no glare over a film */
		under = T->text, pale = T->bg;
	for (int k = 0; k < n; k++) {
		int v = turned ? x + k : y + k;
		if (!view)
			v = LCD_W - 1 - v;
		/* Dark as far as there are letters, whatever the film shows, and then a little less with every line */
		int past = menu ? 0 : v < high / 2 ? v + 1 - TOP : high - 30 - v, dark = (past < 0 ? 26 : past < 13 ? 26 - 2 * past : 0) * fade / 16;
		const uint8_t *row = page_line(v, high);
		uint16_t *p = strip + k * (turned ? 1 : w), *end = p + (turned ? h : w) * next;
		uint16_t color[] = { v >= chosen_y && v < chosen_y + HIGH ? T->sel_text : pale, menu && v >= ROW_Y(M_DELETE - !film.whole) ? T->rec : T->accent };
		if (dark)
			cover(p, end, next, under, (uint32_t)dark);
		if (v >= chosen_y - GLOW && v < chosen_y + HIGH + GLOW)
			for (uint16_t *q = p; q != end; q += next)
				in_light(q, u + step * (int)(q - p) / next, v, wide);
		if (row)
			letters(p, end, next, row, u, step, color);
		SPENT((dark ? 22 : 0) * (turned ? h : w) + (row ? 32 : 0) * (turned ? h : w));
	}
}

void film_send(int x, int y, int w, int h)
{
	if (fade)
		lie_over(x, y, w, h);
	lcd_blit(x, y, w, h, strip);
}

/* Around the picture it is black. */
static void around(int x, int y, int w, int h)
{
	for (int n; w > 0 && h > 0; y += n, h -= n) {
		n = STRIP_H * LCD_W / w < h ? STRIP_H * LCD_W / w : h;
		memset(strip, 0, sizeof(strip));
		film_send(x, y, w, n);
	}
}

/* The page is drawn in these colours, which stand for what is in the mask. x: where its left edge is: the strip is not as wide as
 * the display held sideways. */
static const struct { uint16_t ink, tint, faint, dim; } pen = { 0x07e0, 0xf800, 0x02e0, 0x04e0 };
#define SIGN_W 21 /* so much less room has the name beside the sign of a button */
static int moves; /* the name is too long, and runs, as the film rests */

/* The film's name, or what is over it for now */
WITH_FILM static void title(int x, int w)
{
	int level = app_volume(), most = w - 30, end = most * limits[set.limit] / VOLMAX, y = 2;
	const char *text = toast[0] ? toast : bt_away && (bt_retry || bt_state == BT_CONNECTING || bt_state == BT_STARTING) ? "Reconnecting" : 0;
	const struct icon *icon = &s_vol;
	if (level < 0 && !text && clock_ms() - lit < 1500)
		icon = &s_sun, level = (set.backlight - 1) * VOLMAX / 9, end = most;
	if (level >= 0) {
		g_icon(icon, x + 6, y + 2, pen.ink);
		g_rrect(x + 24, y + 5, end, 6, 3, pen.faint);
		g_rrect(x + 24, y + 5, most * level / VOLMAX, 6, 3, pen.tint);
		return;
	}
	char name[128];
	int back = !text && (int32_t)(again - clock_ms()) > 0, at = x + (back ? 6 : w - 23), edge = toast[0] ? 4 : 6; /* as wide as in other programs */
	pretty_name(name, sizeof(name), file_name);
	if (!menu && !toast[0] && (back || have_vol() || state != PLAYING)) { /* what the button does: M opens the menu. A message has the line for itself */
		g_icon(&k_ring, at, y - 1, pen.tint);
		g_icon(back ? &k_prev : &k_menu, at + 4, y + 3, pen.ink);
		w -= SIGN_W;
		if (back)
			text = "Start over", x += 20;
	}
	moves |= ui_text(&f_body, x + edge, y, w - 2 * edge, text ? text : name, pen.ink, 1) && state == PAUSED;
}

static void times(int x, int y, int w)
{
	char b[16];
	uint32_t t = now() / 1000, whole = length_ms() / 1000;
	int part = whole ? (int)ratio((uint32_t)w - 12, t < whole ? t : whole, whole) : 0;
	time_str(b, t);
	g_text(&f_body, x + 6, y, b, pen.ink);
	time_str(b, whole);
	g_text(&f_body, x + w - 6 - g_width(&f_body, b), y, b, pen.ink);
	g_icon(state == PLAYING || (state == WINDING && goes_on) ? &s_pause : &s_play, x + w / 2 - 6, y + 3, pen.ink); /* what Play does now */
	g_rrect(x + 6, y + 20, w - 12, 4, 2, pen.faint);
	g_rrect(x + 6, y + 20, part, 4, 2, pen.tint);
	g_rrect(x + 2 + part, y + 18, 8, 8, 4, pen.ink);
}

static int deletable(void) { return can_write(store_of(file_dir)); }
static int entries(void) { return M_DELETE - !film.whole + deletable(); }
static int in_row(int i) { return i + (i >= M_WHOLE && !film.whole); }

WITH_FILM static void choices(int x, int w)
{
	static const struct { const struct icon *icon; char text[12]; } row[] = { { &s_repeat, "Turn" }, { &s_video, "Whole film" }, { &s_sun, "Brightness" },
		{ &s_undo, "Start over" }, { &s_bin, "Delete" }, { &s_screen, "Full screen" } };
	for (int i = 0; i < entries(); i++) {
		int e = in_row(i), y = ROW_Y(i);
		char b[4];
		if (e == M_WHOLE && places.how & WHOLE)
			e = M_FULL;
		g_icon(row[e].icon, x + 11, y + 4, i == sel ? pen.ink : pen.tint);
		num_str(b, set.backlight);
		FIT(&f_body, row[e].text, w - 38 - (e == M_LIGHT) * (g_width(&f_body, b) + 4));
		g_text(&f_body, x + 27, y + 2, row[e].text, pen.ink);
		if (e != M_LIGHT)
			continue;
		g_text(&f_body, x + w - 11 - g_width(&f_body, b), y + 2, b, i == sel ? pen.ink : pen.dim);
	}
}

static uint32_t shade(uint32_t c)
{
	uint32_t ink = c >> 8 & 7, tint = c >> 13;
	return tint > ink ? tint | 8 : ink;
}

/* Keeps what has been drawn in the strip, that is at x, v of the page: the shade of each pixel, two in a byte */
static void keep_strip(int x, int v, int high)
{
	const uint16_t *p = strip;
	for (int k = 0; k < STRIP_H; k++) {
		uint8_t *to = v + k < high ? page_line(v + k, high) : 0;
		for (int i = 0; i < LCD_W / 2; i++, p += 2)
			if (to && x / 2 + i < LCD_H / 2)
				to[x / 2 + i] = (uint8_t)(shade(p[0]) | shade(p[1]) << 4);
	}
}

/* part: only the lines with the name, which may have moved */
static void make_page(int part)
{
	int wide = view < 2 ? LCD_H : LCD_W, high = LCD_W + LCD_H - wide;
	moves = 0;
	chosen_y = menu ? ROW_Y(sel) : 2 * LCD_H;
	for (int v = 0; v < (part ? 1 : high); v = v || menu ? v + STRIP_H : LOW_AT(high))
		for (int x = 0; x < wide; x += LCD_W) {
			g_strip(0, LCD_W, v, STRIP_H);
			memset(strip, 0, sizeof(strip));
			title(-x, wide);
			if (menu)
				choices(-x, wide);
			else
				times(-x, high - 30, wide);
			keep_strip(x, v, high);
			SPENT(120000);
			wdt_feed();
		}
	if (!moves)
		ui_scroll = 0;
}

/* Goes past the second picture behind the one that next() has found, and returns where it is. 0 = there is none */
static uint32_t past_whole(void)
{
	struct spot *s = &walk[PICTURE].to;
	uint32_t at = s->at;
	const uint8_t *p = look(PICTURE, at, 8);
	if (!is_picture(p, film.whole) || le32(p + 4) > film.size - at)
		return 0;
	s->at = behind(at, le32(p + 4));
	listed++;
	return at + 8;
}

/* What next() has found is the picture to be shown, or the whole one behind it. */
static void to_show(void)
{
	const struct walk *w = &walk[PICTURE];
	uint32_t at = w->data, size = w->size, whole = film.whole && places.how & WHOLE ? past_whole() : 0;
	if (whole)
		at = whole, size = w->to.at - whole;
	if (size)
		shown = at, shown_size = size, fresh = 1;
}

/* As large as there is room, at most twice as large as it is. One that nearly fits stays as it is, and sharp. */
static void fit(void)
{
	int turned = view < 2, most[2] = { turned ? LCD_H : LCD_W, turned ? LCD_W : LCD_H }, of[2] = { (int)film.w, (int)film.h }, to[2];
	if (film.whole || of[0] < 1 || of[1] < 1 || of[0] > 4096 || of[1] > 4096)
		of[0] = mjpeg.way[0].of, of[1] = mjpeg.way[1].of;
	int k = of[0] * most[1] < of[1] * most[0]; /* the side that decides */
	int size = of[k] <= most[k] && of[k] * 10 > most[k] * 9 ? of[k] : 2 * of[k] < most[k] ? 2 * of[k] : most[k];
	to[k] = size, to[!k] = of[!k] * size / of[k];
	for (int i = 0; i < 2; i++) {
		struct way *way = &mjpeg.way[i];
		if (to[i] * way->unit > way->of * 32)
			to[i] = way->of * 32 / way->unit;
		way->to = to[i] < 2 ? 2 : to[i] & ~1;
		way->at = (most[i] - way->to) / 4 * 2;
	}
	mjpeg_fit(turned, view == 1, !view ^ (int)film.amv);
	all = 1;
}

/* What is over the picture is wanted. */
static int wanted(void)
{
	return state != PLAYING || (int32_t)(until - clock_ms()) > 0 || toast[0] || app_volume() >= 0;
}

/* That of the picture which begins at p, or of what is in memory of it */
static const uint8_t *end_of(const uint8_t *p)
{
	uint32_t there = held - (uint32_t)(p - mem);
	return p + (there < shown_size ? there : shown_size);
}

/* So many ms until it is time for the next picture; and is that more than drawing one takes? */
static int32_t time_left(void) { return (int32_t)(picture_ms(walk[PICTURE].to.n[PICTURE]) - now() - early); }
static int idle(void) { return state != PLAYING || over || time_left() > 2 * (int32_t)early; }

#define SLICE (12 * CYCLES_PER_MS) /* work at a time: the keys are looked at in between */
/* The picture at `shown`: begins to draw it. 0 = it is none */
static int picture(void)
{
	static uint32_t made_t;
	int was = fade;
	uint32_t n = shown_size < READ ? shown_size : READ; /* its head, as a rule */
	const uint8_t *p = window(PICTURE, shown, in_memory(shown, n) ? n : WINDOW), *q = p + 2;
	hear();
	if (film.amv)
		mjpeg_bare((int)film.w, (int)film.h);
	else if (!(q = mjpeg_head(p, end_of(p))) && !in_memory(shown, shown_size))
		p = window(PICTURE, shown, WINDOW - 1), q = mjpeg_head(p, end_of(p));
	drawn = clock_ms();
	if (!q || p[0] != 0xff || p[1] != 0xd8)
		return 0;
	if (mjpeg.stale)
		fit();
	if (wanted())
		fade = fade < 11 ? fade + 6 : 16;
	else
		fade = fade > 4 ? fade - 4 : 0;
	if (!was)
		ui_scroll = 0; /* a long title begins with its beginning */
	int calm = idle(), due = all || !was || clock_ms() - made_t > (calm ? 200 : 400); /* rather a page that is late than a picture */
	if (fade && fade >= was && (due || (moves && calm))) {
		if (due)
			made_t = clock_ms();
		make_page(!due);
	}
	if (all || fade || was) {
		const struct way *across = &mjpeg.way[view < 2], *down = &mjpeg.way[view == 2];
		int x = across->at + across->to, y = down->at + down->to;
		all = 0;
		around(0, 0, across->at, LCD_H);
		around(x, 0, LCD_W - x, LCD_H);
		around(across->at, 0, across->to, down->at);
		around(across->at, y, across->to, LCD_H - y);
	}
	safe();
	mjpeg_begin(q, mjpeg.safe);
	return 1;
}

/* ---- the film ---- */
static void jump(uint32_t ms)
{
	uint32_t end = length_ms();
	state = WINDING;
	at_ms = end && ms > end ? end : ms;
	wound = clock_ms();
	drawing = fresh = over = silent = filled = 0;
	audio_start(film.out, ms != 0);
	go(at_ms);
}

/* Both walkers go to where it was left, or to its beginning. Returns the time from which it is to go on. */
static uint32_t go_there(void)
{
	const struct spot *s = left_at(id);
	if (s && kind(look(PICTURE, s->at, 16)) != film.by) /* it is another file */
		s = 0;
	walk[PICTURE].to = walk[film.by].here = s ? *s : film.first;
	return s ? picture_ms(s->n[PICTURE]) - LEFT_BACK : 0;
}

static int leaving, ended;
static uint32_t pressed; /* the last button before that */
static void leave(const char *why)
{
	if (why)
		app_say(why);
	leaving = 1;
	pressed = hand_t;
	key_inject = KEY_BACK;
}

/* Opens the film file_name: it goes on where it was left. If it is none, that is said. */
WITH_FILM static void begin_film(void)
{
	struct walk *w = &walk[PICTURE];
	uint32_t ms;
	state = NO_FILM;
	app_full = 0;
	fade = shown_size = 0;
	audio_drop();
	memset(&film, 0, sizeof(film));
	memset(walk, 0, sizeof(walk));
	mjpeg_open();
	if (!load_file())
		return;
	id = film_id(file_name);
	if (!film_open())
		return;
	film_list();
	if (!film.bits)
		film.hz = film.out = 8000, film.block = film.samples = film.channels = 1;
	w->to = walk[SOUND].to = film.first;
	for (int i = 0; i < 10 && !shown_size && next(PICTURE, 1000); i++)
		to_show();
	film.by = film.bits && next(SOUND, 300) && sound_ms(walk[SOUND].size) > picture_ms(1);
	view = turned_begin(film.w > film.h ? (int)(places.how & LEFT) : UPRIGHT, app_next == FROM_SHELF);
	if (!shown_size || !picture())
		return;
	app_full = goes_on = all = 1;
	until = clock_ms() + 5000;
	ms = go_there();
	if (ms)
		shown_size = 0; /* its first picture is not wanted, not even for a moment */
	if (film.stream[SOUND] != NONE && !film.bits)
		app_say("Can't play its sound");
	again = clock_ms() + (ms ? 4000 : 0);
	jump(ms);
	saved = clock_ms();
}

/* One reading that fails does not make it a file that is none: the storage gets three more chances. */
static void load_film(void)
{
	for (int i = 0; i < 4; i++) {
		begin_film();
		if (state != NO_FILM || !failed || (store_of(file_dir) == CARD && disk_card() != 1))
			return;
		disk_forget(store_of(file_dir));
	}
	leave("Can't read it");
}

static void stop(void)
{
	at_ms = now();
	state = PAUSED;
	audio_halt();
	rested = clock_ms() | 1;
}

/* A card may take half a second for that: the display is to show first what the button did, and the next press is not to come meanwhile, as
 * it would be lost. */
static void save(void)
{
	rested = 0;
	remember(walk[film.by].here);
}

/* At the end. The shelf shows then what comes next, and goes on with it. */
static void finish(void)
{
	static const struct spot none;
	remember(none);
	state = NO_FILM; /* its last picture stays until there is something else */
	ended = 1;
	leave(0);
}

/* Reading failed: the card may be out, or it was only for a moment. */
WITH_FILM static void trouble(void)
{
	static uint32_t last;
	static int tries;
	if (state == PLAYING)
		goes_on = 1;
	at_ms = now();
	state = menu ? PAUSED : WINDING;
	audio_drop();
	if ((store_of(file_dir) == CARD && disk_card() != 1) || (tries && clock_ms() - last < 400))
		return; /* out: the shell sees to that. Or it gets a moment */
	tries = clock_ms() - last < 10000 ? tries + 1 : 1;
	last = clock_ms();
	if (tries > 4)
		leave("Can't read it");
	else if (load_again() && !menu)
		jump(at_ms);
	all = 1;
}

/* Finds the picture to be drawn next, if it is time for one. t: since when this tick has been at work */
static void choose(uint32_t t)
{
	struct walk *w = &walk[PICTURE];
	int to = wanted() ? 16 : 0, jumped = 0;
	if (time_left() > 0)
		ahead = clock_ms();
	int32_t late = clock_ms() - ahead < 500 ? (int32_t)early : 0; /* so much is made up for: the drawing keeps up on the whole */
	while (!over && time_left() <= (fresh ? -late : 0)) {
		uint32_t n = ratio(now() + early, film.rate, film.scale);
		struct spot s = w->to;
		chosen = clock_ms();
		if (n > s.n[PICTURE] + 2 && !jumped++) { /* late. Best is where the sound is being read, for then both come with one reading again */
			const struct walk *ear = &walk[SOUND];
			if (film.bits && !ear->lost && ear->to.n[PICTURE] > s.n[PICTURE] + 2 && ear->to.n[PICTURE] <= ratio(now() + 300, film.rate, film.scale))
				w->to = ear->to, w->lost = 0;
			else if (look_up(&s, PICTURE, n))
				w->to = s, w->lost = 0;
		}
		if (cycles() - t > SLICE) {
			if (clock_ms() - drawn < 500) /* drawing one of these would make it worse */
				return;
			break;
		}
		if (!next(PICTURE, A_MOMENT)) {
			over = at_end(PICTURE);
			break;
		}
		to_show();
		hear();
	}
	/* The same one once more, if what lies over it changes, and the next one does not come too late for that */
	uint32_t ago = clock_ms() - drawn;
	if (fresh || (shown_size && (all | fade | to) && ago > (all || fade != to ? 40 : moves ? 45 : 1000)
		&& (idle() || ago > 250))) {
		if (!fresh)
			chosen = 0; /* how long ago that was says nothing */
		drawing = picture(), fresh = 0;
	} else if (over && silent > 3 && state == PLAYING)
		finish();
}

static void turn(int to)
{
	view = to;
	if (film.w > film.h && view < 2)
		places.how = (places.how & ~LEFT) | (uint32_t)view;
	mjpeg.stale = 1;
	all = 1;
}

/* Reads sound on, and writes down where the film is at a moment when what has been read lasts for that */
static void hear_and_save(void)
{
	brim = state == PLAYING && clock_ms() - saved > 60000 && sound_at(250) < RING && !nand_due(); /* writing may take so long */
	hear();
	if (brim && (no_more || gone || put - taken > RING - READ))
		remember(walk[film.by].here);
	if (rested && state == PAUSED && !drawing && (int32_t)(clock_ms() - rested) > 300 && clock_ms() - hand_t > 1000)
		save();
}

/* Draws the picture in work on for a while, or chooses the next one */
static void draw_on(void)
{
	uint32_t t = cycles();
	int way = drawing || by_hand ? view : turned(view);
	if (way != view)
		turn(way);
	if (!drawing)
		choose(t);
	while (drawing && cycles() - t < SLICE)
		if (!(drawing = mjpeg_row()) && chosen && state == PLAYING) {
			uint32_t took = (drawn - chosen + clock_ms() - chosen) / 2;
			early = took > early ? (early + took + 1) / 2 : (early * 7 + took) / 8; /* rather too early than too late */
			early = early < 100 ? early : 100;
		}
}

/* The next picture is read before its time comes */
static void read_ahead(void)
{
	if (film.whole && in_memory(walk[PICTURE].to.at, 8)) /* what comes next begins behind it */
		past_whole();
	if ((int32_t)(held - (walk[PICTURE].to.at - begins)) <= WINDOW - FLASH_PAGE)
		window(PICTURE, walk[PICTURE].to.at, WINDOW);
}

static void tick(void)
{
	guard_poll();
	guard_take_event(); /* put in: it goes on in them */
	if (state == NO_FILM)
		return;
	if (failed) {
		trouble();
		return;
	}
	if (state == PLAYING) {
		app_awake();
		if (guard_must_pause()) {
			stop();
			app_play(0);
			return;
		}
	} else if (state == WINDING && !drawing && clock_ms() - wound >= (runs ? 400u : (int32_t)(drawn - wound) < 0 ? 300u : 0)) { /* its picture first */
		state = PAUSED;
		runs = 0;
		if (goes_on)
			play();
	}
	hear_and_save();
	draw_on();
	hear();
	if (!drawing && state == PLAYING)
		read_ahead();
}

static void scene(void)
{
	all = 1;
	if (app_full)
		return;
	char name[128];
	pretty_name(name, sizeof(name), file_name);
	ui_names(name, T->dim);
	ui_page(56, &i_video, "Can't play this", "Make it ready on the computer first");
	if (deletable())
		ui_button(3, KEY_Y, &k_menu, "Delete");
}

static int open(void)
{
	if (!player_film())
		return 0;
	memset(mem, 0, CODEC_MEM);
	make_steps();
	places_read();
	feed_also = pump;
	/* Somebody has pressed Play, two seconds ago if the shelf has told how to hold it. Or it follows another film: that has ended six seconds ago
	 * at most, and headphones that were pulled out since then keep the speaker off as well. Or else it is back after an alarm (app_end()), and
	 * rests until somebody presses Play */
	int follows = app_next == FROM_SHELF && app_page, asked = follows || clock_ms() - hand_t < 3000;
	if (follows)
		app_page = 0;
	if (asked)
		guard_user_play();
	load_film();
	goes_on &= asked;
	return 1;
}

/* M was pressed: the film rests meanwhile. */
static void menu_open(void)
{
	goes_on = state == PLAYING || (state == WINDING && goes_on);
	stop();
	audio_drop();
	menu = 1;
	sel = fade = 0;
	all = 1;
	keys_anew();
}

static void menu_close(uint32_t ms)
{
	menu = 0;
	all = 1;
	if (state == NO_FILM)
		app_draw(0, LCD_H);
	else
		jump(ms); /* the menu was where the sound had been */
}

/* The film's file goes. 0 = that is done */
WITH_FILM static int erase(void)
{
	app_say("Deleting");
	if (state != NO_FILM && picture()) /* a large file takes a while */
		while (mjpeg_row())
			;
	if (f_unlink(path()) != FR_OK) {
		app_say("Can't delete it");
		load_again();
		menu_close(at_ms);
		return 1;
	}
	app_say("Deleted");
	return 0;
}

WITH_FILM static void menu_key(int k)
{
	int n = entries(), e = in_row(sel);
	if (k == KEY_MENU || k == KEY_DOWN) {
		sel = (sel + (k == KEY_DOWN ? 1 : n - 1)) % n;
	} else if (k == KEY_BACK || (k == KEY_PREV && e != M_LIGHT)) {
		menu_close(at_ms);
	} else if (k == KEY_PLAY || k == KEY_NEXT || k == KEY_PREV) {
		if (e == M_TURN)
			by_hand = 1, turn((view + 1) % 3);
		else if (e == M_WHOLE)
			places.how ^= WHOLE, menu_close(at_ms);
		else if (e == M_LIGHT)
			light_step();
		else if (e == M_DELETE)
			app_ask(&i_video, 0, 0, 0);
		else
			goes_on = 1, menu_close(0);
	}
	all = 1;
}

/* Back, or the power button, after whose menu it goes on */
static int stop_for(int k)
{
	int was = state == PLAYING || (state == WINDING && goes_on);
	stop();
	save(); /* at once, as the player may be switched off now */
	guard_quiet();
	if (was)
		state = WINDING, goes_on = 1;
	return k == KEY_POWER;
}

static void play_or_pause(void)
{
	if (state == PLAYING || (state == WINDING && goes_on)) {
		stop();
		app_play(0);
	} else if (app_play(1)) {
		play();
	}
}

/* M and Down: the volume of players without buttons for it, while the film plays. Otherwise the menu and the light */
static void volume_or_menu(int k)
{
	if (!have_vol() && state == PLAYING) {
		key_inject = k == KEY_MENU ? KEY_VOLUP : KEY_VOLDN;
	} else if (k == KEY_DOWN) {
		light_step();
		lit = clock_ms();
	} else {
		menu_open();
	}
}

/* Ten seconds on or back; held, the steps grow. to_begin: back to the beginning of the film */
static void wind(int k, int to_begin)
{
	uint32_t t = now(), step = 10000, end = length_ms();
	if (state != WINDING)
		goes_on = state == PLAYING, runs = 0;
	if (k == KEY_FWD || k == KEY_RWD)
		step *= 1 + (uint32_t)runs++ / 4;
	if (k == KEY_PREV || k == KEY_RWD)
		jump(t > step && !to_begin ? t - step : 0);
	else if (k == KEY_NEXT || t + step + 3000 < end)
		jump(t + step);
	else /* its last seconds are still to be seen */
		jump(end > t + 3000 ? end - 3000 : t);
}

static int key(int k)
{
	int to_begin = k == KEY_PREV && (int32_t)(again - clock_ms()) > 0;
	if (k == KEY_YES)
		return erase();
	if (menu) {
		menu_key(k);
		return 1;
	}
	if (state == NO_FILM) {
		if (k == KEY_MENU && deletable())
			app_ask(&i_video, 0, 0, 0);
		return k != KEY_BACK;
	}
	if (k == KEY_BACK || k == KEY_POWER)
		return stop_for(k);
	until = clock_ms() + 3000;
	ui_scroll = 0;
	again = clock_ms();
	all = 1; /* a film that rests is drawn once a second otherwise */
	if (k == KEY_PLAY)
		play_or_pause();
	else if (k == KEY_MENU || k == KEY_DOWN)
		volume_or_menu(k);
	else
		wind(k, to_begin);
	return 1;
}

static void close(void)
{
	if (leaving) {
		ended &= !key_inject || hand_t == pressed; /* unless somebody has pressed Back at that very moment: then nothing follows */
		key_inject = KEY_NONE; /* it may be closed because the card is out, just before that key comes */
		hand_t = pressed;      /* and if it has come, nobody has pressed it */
	}
	if (ended && app_next == FROM_SHELF && !ringing)
		app_page = (uint8_t)(1 + view);
	if (state == PLAYING || state == WINDING) /* switched off meanwhile */
		stop();
	if (rested && state != NO_FILM)
		save();
	state = NO_FILM;
	feed_also = 0;
	turned_end();
	audio_drop();
	guard_off();
	settings_save();
}

APP_HEAD app_videos = { APP_MAGIC, open, scene, key, tick, close, 1, 1, 0 };
