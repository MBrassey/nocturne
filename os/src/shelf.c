/* The shelf of Videos (shelf.h). A film is its picture where it was left, a folder a pile with the picture of the film that is on next in it. See app.h and
 * docs/dev/videos.md.
 *
 * To find and to draw a picture takes some 30 ms, so none is kept; next time the film may stand somewhere else anyway. It comes from the file straight into
 * the strips that go to the display (film_jpeg.h), and on the way each of them gets what stands over the picture. Music goes on meanwhile. */
#include <string.h>
#include "app.h"
#include "ui.h"
#include "keys.h"
#include "library.h"
#include "player.h"
#include "fs.h"
#include "load.h"
#include "mjpeg.h"
#include "turned.h"
enum { FIND, JPEG };           /* its parts (shelf.h). JPEG is what makes a picture */
#define PART_FILE "NOCSHEL0APP"
#define PART_AT shelf_part
#define PART_MOST __shelf_part_most
#define PART_OF ".shelf_"

#define KIND VIDEOS
static const char kind_name[] = "Videos"; /* no #define: mklang.py would not see it */
#define HEAP 6144 /* after the names of the folder: what the decoder looks up, and behind it a piece of the film's file */
#define LOOK 8
#define LOOK_FIRST 6
#define mem ((uint8_t *)(heap + (2 << LOOK)))
#define WINDOW (HEAP - (8 << LOOK) - 4)

/* The page stands upright, or lies as the film did that was on before it, and as somebody holds the player (turned.h). Then it is wider than the
 * strip, and drawn in two parts: `left` is the first column in the strip */
static int view, left;
#define WIDE (view == UPRIGHT ? LCD_W : LCD_H)
#define HIGH (view == UPRIGHT ? LCD_H : LCD_W)
static void to_display(int y, int w, int h);
#define SHOW to_display
#define DIMMED (stage == TURN ? 13 : 0) /* all of it as dark as veil() gets, or its edges would be seen */
#include "shelf.h"
#undef WITH_FILM
#define WITH_FILM ALSO(FIND) /* what the files know is only read there */
#define FILM_HERE ALSO(FIND)
#include "film_head.h"

/* ---------- a film ---------- */

static uint32_t *const ahead[2] = { heap, heap + (1 << LOOK) };
static struct mjpeg still;        /* the decoder's (mjpeg.h). That of the films that play has another one */
#define mjpeg still
#define film_more still_more
#define TILE 32
#define TILE_H STRIP_H
static void film_more(void);
#include "film_jpeg.h"

static FIL file;
static uint8_t is_open, failed;
static uint32_t shown, shown_n;   /* its picture: where that is in the file, and how long */

/* To go back in a file FatFs follows its clusters from the first one on. In the middle of a large file that takes a quarter of a second, and to draw
 * a picture once more is to go back. So it goes on from where it stood: at the last piece that was read, or at the one in which the picture begins */
static struct stood { uint32_t at, cluster; } stood[2], stood_still;

static void shut(void)
{
	if (is_open)
		f_close(&file);
	is_open = failed = broke = 0;
	mem_n = shown_n = 0;
	memset(stood, 0, sizeof(stood));
}


static int go_back(uint32_t to)
{
	const struct stood *s = &stood[stood[0].at > to];
	if (f_tell(&file) > to && s->at <= to && s->cluster)
		file.fptr = s->at, file.clust = s->cluster;
	if (f_lseek(&file, to) != FR_OK)
		return 0;
	stood[0].at = to, stood[0].cluster = file.clust;
	return 1;
}

/* So many bytes of the file, together in memory. Behind its end there are zeros, and also when that takes too long for the beginning of a film: it may
 * lead from one place to the next, and nowhere */
static const uint8_t *have(uint32_t at, uint32_t n)
{
	uint32_t skip = at - mem_at;
	if (skip > mem_n || n > mem_n - skip) { /* no sum with `at`: a damaged length leads to the last bytes below 4 GB, too */
		UINT got = 0;
		mem_at = at & ~511u; /* whole sectors are the fastest */
		if (at - mem_at + n > WINDOW)
			mem_at = at;
		player_fill();
		if (stage == HEAD && (pressed() || clock_ms() - since > 400))
			failed = 1;
		else if (!go_back(mem_at) || f_read(&file, mem, WINDOW, &got) != FR_OK)
			failed = broke = 1;
		memset(mem + got, 0, WINDOW - got);
		mem_n = WINDOW;
		if (at == shown)
			stood[1] = stood[0];
		player_fill();
	}
	return mem + (at - mem_at);
}

static const uint8_t *look(int who, uint32_t at, uint32_t n)
{
	(void)who;
	return have(at, n);
}
static void sound_is(const uint8_t *d) { (void)d; }

/* A picture is in memory from `at` on. So far a block may begin: */
ALSO(JPEG) static void go_on(uint32_t at)
{
	uint32_t end = shown + shown_n, held = mem_at + mem_n - BLOCK_MOST;
	still.p = mem + (at - mem_at);
	still.safe = mem + ((end < held ? end : held) - mem_at);
}

ALSO(JPEG) static void film_more(void)
{
	uint32_t at = mem_at + (uint32_t)(still.p - mem);
	if (at < shown + shown_n && !failed) {
		have(at, BLOCK_MOST + 8);
		go_on(at);
		return;
	}
	still.over += 100; /* that was all of it */
	mem_n = 0;
	memset(mem, 0, WINDOW);
	still.p = mem;
	still.safe = mem + WINDOW - BLOCK_MOST;
}

/* As large as the display: what it is too wide or too high for is cut off on both sides. But no larger than twice as large as it is */
ALSO(JPEG) static void fit(void)
{
	static const float scale[8] = { 1, 1.387039845f, 1.306562965f, 1.175875602f, 1, 0.785694958f, 0.541196100f, 0.275899379f };
	const int most[2] = { WIDE, HIGH };
	struct way *way = still.way;
	int k = way[0].of * HIGH > way[1].of * WIDE, to = way[k].of * 2 < most[k] ? way[k].of * 2 : most[k], n = 0;
	way[!k].to = way[!k].of * to / way[k].of;
	way[k].to = to;
	for (int i = 0; i < 2; i++) {
		if (way[i].to * way[i].unit > way[i].of * TILE)
			way[i].to = way[i].of * TILE / way[i].unit;
		way[i].to = way[i].to < 2 ? 2 : way[i].to & ~1;
		way[i].at = (most[i] - way[i].to) / 4 * 2;
	}
	way[1].back = (int)film.amv; /* those lie upside down */
	for (int i = 0; i < pic.parts; i++) {
		struct part *part = &pic.part[i];
		for (int k = 0; k < 2; k++) { /* for fewer pixels, only the coefficients that they can show */
			int of = way[k].of * part->n[k], to = way[k].to * pic.part[0].n[k] / (i ? 2 : 1);
			part->keep[k] = (uint8_t)(to < of ? (8 * to + of - 1) / of : 8);
		}
		for (int k = 0; k < 64; k++) {
			int u = zigzag[k] & 7, v = zigzag[k] >> 3;
			float f = (float)pic.q[part->q][k] * (i == 0 ? 64 : i == 1 ? 64 * 1.772f / 2 : 64 * 1.402f / 2) * scale[u] * scale[v];
			part->put[k] = (uint32_t)(u < part->keep[0] && v < part->keep[1] ? (int32_t)(f + 0.5f) : 0) << 16 | (uint32_t)(u * 8 + v) * 2;
		}
		for (int k = 0; k < part->n[0] * part->n[1]; k++, n++) {
			pic.block[n].part = (uint8_t)i;
			pic.block[n].x = (uint8_t)(k % part->n[0]), pic.block[n].y = (uint8_t)(k / part->n[0]);
		}
	}
	pic.blocks = n;
	make_waves();
	memset(tile, 0, sizeof(tile)); /* no colours, if the picture has none */
	still.stale = 0;
}

/* The next unit: w of its columns, from c on, and h of its rows, from r on. w = 0: none of it is to be seen, it is only passed */
ALSO(JPEG) static void unit(uint16_t *to, int c, int w, int r, int h)
{
	int16_t n[64] __attribute__((aligned(4)));
	for (int i = 0; i < pic.blocks; i++) {
		int which = pic.block[i].part, x = pic.block[i].x, y = pic.block[i].y;
		struct part *part = &pic.part[which];
		if (still.p > still.safe)
			film_more();
		int last = block(part, n);
		if (!w)
			continue;
		if (!which)
			sample(part, n, last, pic.place[0] + c, w, x, pic.place[1] + r, h, y, tile[0]);
		else
			sample(part, n, last, pic.mid[0] + c / 2, w / 2, x, pic.mid[1] + r / 2, h / 2, y, tile[TILE_H] + (which - 1) * TILE / 2);
	}
#ifdef SIM /* it takes the player's time, too, as counted for mjpeg.c */
	void sim_work(unsigned us);
	for (int i = 0; i < pic.blocks; i++)
		sim_work(w ? 6u + pic.part[pic.block[i].part].keep[0] * pic.part[pic.block[i].part].keep[1] * 3u / 4 : 6u);
	sim_work((unsigned)(w * h / 2));
#endif
	for (int y = 0; w && y < h; y += 2, to += 2 * LCD_W)
		colour((const word *)tile[y], (const word *)tile[TILE_H + y / 2], to, LCD_W, w);
}

/* All units beside each other: h rows of them, from r on, as far as they are in these columns of the page */
ALSO(JPEG) static void units(int r, int h)
{
	int end = left + LCD_W < WIDE ? left + LCD_W : WIDE;
	const struct way *x = &still.way[0];
	for (int u = 0; u * x->unit < x->of && still.over < 9; u++) {
		if (pic.every && !pic.left--)
			mark(), pic.left--;
		aim(0, u);
		int c = x->pos < left ? left - x->pos : 0, w = (x->pos + x->n > end ? end - x->pos : x->n) - c;
		unit(strip + x->pos + c - left, c, w > 0 && h ? w : 0, r, h);
	}
}

/* ---------- on the display ---------- */

#define TURNS 2000                /* ms the little player is on show, */
#define WAITS 5000                /* and until the ring is closed */
#define ASLEEP 7200000            /* nobody has pressed a button for so long: nothing more begins by itself */

static int name_y(void) { return HIGH - (one.begun ? 47 : 40) - LINE_H * (one.lines - 1); }

/* How the player is to be held for a wide film, without a word: it turns, and its display lights up. t: ms since it began */
PART(JPEG) static void little_player(int t)
{
	float k = (float)(t < 500 ? 0 : t > 1200 ? 700 : t - 500) / 700, c, n; /* cosine and sine of a quarter of a turn, softly */
	k = k * k * (3 - 2 * k) * 1.5708f;
	n = k - k * k * k / 6 + k * k * k * k * k / 120;
	c = g_root(1 - n * n > 0 ? 1 - n * n : 0);
	if (places.how & LEFT)
		n = -n;
	int bright = 64 + t * 160 / TURNS; /* of 256. Between two of the 16 steps that g_mix() has, so it gets brighter evenly */
	uint16_t shines = g_mix(g_mix(T->bg, T->accent, bright >> 4), g_mix(T->bg, T->accent, (bright >> 4) + 1), bright & 15);
	for (int y = g_y0; y < g_y1; y++) {
		uint16_t *to = g_line(y);
		for (int x = 20; x < LCD_W - 20; x++) {
			float dx = (float)x - 63.5f, dy = (float)y - 88.5f, a = dx * c - dy * n, b = dx * n + dy * c; /* there it is upright */
			a = __builtin_fabsf(a);
			float p = a - 13, q = __builtin_fabsf(b) - 27, r; /* the distance from its edge, which is round at the corners */
			p = p > 0 ? p : 0, q = q > 0 ? q : 0;
			r = g_root(p * p + q * q) - 6;
			int out = (int)((1.8f - __builtin_fabsf(r)) * 16), hole;
			float in = 17 - __builtin_fabsf(b + 9); /* how far inside its display */
			in = in < 14 - a ? in : 14 - a;
			if (r < 0)
				to[x] = g_mix(T->bg, shines, in <= 0 ? 0 : (int)((in < 1 ? in : 1) * 16));
			r = g_root(a * a + (b - 19) * (b - 19)) - 6;
			hole = (int)((1.3f - __builtin_fabsf(r)) * 16);
			out = out > hole ? out : hole;
			if (out > 0)
				to[x] = g_mix(to[x], T->text, out > 16 ? 16 : out);
		}
	}
}

/* The next film begins when this is closed: `part` of 1024 of it, clockwise from the top. That is found along a square on its corner, right to a
 * hundredth. cx, cy: its middle */
static void closing(int cx, int cy, int part)
{
	for (int y = -20; y < 20; y++) {
		uint16_t *p = g_line(cy + y);
		for (int x = -20; p && x < 20; x++) {
			int u = 2 * x + 1, v = 2 * y + 1, high = __builtin_abs(v), at = cx + x - left;
			int r = (int)(8 * g_root((float)(u * u + v * v))), k = 36 - __builtin_abs(r - 272); /* 16ths of a pixel */
			if ((unsigned)at >= LCD_W || r > 310)
				continue;
			int turn = 256 * v / (__builtin_abs(u) + high), on = part - (u < 0 ? 768 - turn : 256 + turn);
			int sign = (19 - u) * 9 - high * 16 < (u + 12) * 16 ? (19 - u) * 9 - high * 16 : (u + 12) * 16; /* Play, inside */
			uint16_t c = g_mix(p[at], T->bg, r < 272 ? 10 : 0);
			on = 8 + on * 3 / 2; /* its end is soft, too: so it moves on evenly, and not by whole pixels */
			c = g_mix(c, g_mix(T->line, T->accent, on < 0 ? 0 : on > 16 ? 16 : on), k < 0 ? 0 : k > 16 ? 16 : k);
			p[at] = g_mix(c, T->text, sign < 0 ? 0 : sign > 16 ? 16 : sign);
		}
	}
}


/* What stands over the picture, or alone on the dark. Its page may be wider than the strip: `left` is the first column there */
static void words(void)
{
	char b[TR_ROOM], c[16];
	int y = name_y(), middle = (y + 8) / 2;
	const char *title = ring ? "Next" : *cwd ? path_name(cwd) : kind_name;
	if (view == UPRIGHT)
		ui_names(title, T->dim);
	else if (!ui_told())
		ui_text(&f_body, 6 - left, 2, WIDE - 12, title, T->dim, 0);
	if (stage == TURN) {
		little_player((int)(clock_ms() - since));
		return;
	}
	if (flies) {
		put_large(middle);
	} else if (stage == NEXT) {
		closing(WIDE / 2, middle, (int)(clock_ms() - since) * 1024 / WAITS);
	} else if (!light && stage == REST) { /* there is no picture */
		const struct icon *sign = one.is_folder ? &i_folder : &i_video;
		g_sign(sign, (WIDE - sign->w) / 2 - left, middle - sign->h / 2, T->accent);
	}
	for (int i = 0; i < one.lines; i++, y += LINE_H)
		ui_text(&f_bold, 6 - left, y, WIDE - 12, one.line[i], T->text, 0);
	*b = 0;
	if (one.inside || !(one.plays | !one.is_folder)) {
		tr_num(b, one.inside == 1 ? "_ video" : "_ videos", (uint32_t)one.inside);
	} else if (one.begun) {
		static const char forms[][7] = { "_ of _", "_/_", "_" };
		char from[16];
		time_str(from, (uint32_t)one.begun);
		time_str(c, (uint32_t)one.whole);
		for (int i = 0; i < 3 && (!i || g_width(&f_body, b) > WIDE - 32); i++) { /* both may have hours */
			tr_put(b, forms[i], from);
			tr_put(b, b, c);
		}
		int way = WIDE - 14;
		g_rrect(6 - left, HIGH - 7, way, 3, 1, T->line);
		g_rrect(6 - left, HIGH - 7, one.begun < one.whole ? way * one.begun / one.whole : way, 3, 1, T->accent);
	} else if (one.whole) {
		time_str(b, (uint32_t)one.whole);
	}
	ui_text(&f_body, 6 - left, y + 1, WIDE - 32, one.plays || one.is_folder ? b : "Can't play this", T->dim, 0);
	if (stage != NEXT && (one.plays || !one.is_folder))
		ui_button(WIDE - 23 - left, y, &k_play, 0);
	if (view == UPRIGHT)
		scroll_bar(nth - 1, 1, all);
}

/* What is in the strip, h rows of the page from y on, w columns: to where the display has them */
static void to_display(int y, int w, int h)
{
	enum { PIECE = 32 };
	uint16_t *to = (uint16_t *)(void *)tile; /* there is no unit in it now */
	if (view == UPRIGHT) {
		lcd_blit(0, y, LCD_W, h, strip);
		return;
	}
	for (int u = 0; u < w; u += PIECE) {
		for (int i = 0; i < PIECE * h; i++)
			to[i] = view ? strip[i % h * LCD_W + u + PIECE - 1 - i / h] : strip[(h - 1 - i % h) * LCD_W + u + i / h];
		lcd_blit(view ? y : LCD_W - y - h, view ? LCD_H - left - u - PIECE : left + u, h, PIECE, to);
	}
}

/* Draws a row of the picture's units. If it has more rows than a strip, or the page is wider, their data is read again */
ALSO(JPEG) static void units_in_strips(const struct way *y)
{
	int begin = y->pos < 0 ? -y->pos : 0, last = y->pos + y->n > HIGH ? HIGH - y->pos : y->n, twice = 0;
	if (begin >= last)
		units(0, 0);
	uint32_t at = mem_at + (uint32_t)(still.p - mem), bits = still.bits, used = still.used;
	int32_t before[3] = { pic.part[0].before, pic.part[1].before, pic.part[2].before };
	int to_mark = pic.left;
	for (int r = begin, h; r < last; r += h) {
		h = last - r < STRIP_H ? last - r : STRIP_H;
		for (left = 0; left < WIDE; left += LCD_W) {
			if (twice++ && still.over < 9) {
				have(at, BLOCK_MOST + 8);
				go_on(at);
				still.bits = bits, still.used = used, pic.left = to_mark;
				for (int i = 0; i < 3; i++)
					pic.part[i].before = before[i];
			}
			memset(strip, 0, sizeof(strip));
			units(r, h);
			send(y->pos + r, h);
		}
		left = 0;
	}
}

/* The page with its picture. 0 = that is none */
static int fresh;                 /* it is of another film than the one before */
PART(JPEG) static int picture(void)
{
	HERE(JPEG);
	if (fresh)
		forget();
	fresh = 0;
	uint32_t n = shown_n < WINDOW - 512 ? shown_n : WINDOW - 512;
	const uint8_t *p = have(shown, n), *q = p + 2;
	n = mem_at + mem_n - shown;
	if (film.amv)
		no_head((int)film.w, (int)film.h);
	else
		q = read_head(p, p + (n < shown_n ? n : shown_n));
	if (failed || !q || p[0] != 0xff || p[1] != 0xd8)
		return 0;
	if (still.stale)
		fit();
	again = 0;
	go_on(mem_at + (uint32_t)(q - mem));
	pic.rows = 0;
	restart();
	const struct way *y = &still.way[1];
	int top = y->at, end = y->at + y->to;
	empty(0, top);
	for (int u = 0; u * y->unit < y->of; u++) {
		if (pressed()) { /* it is drawn again after that, or another one */
			again = 1;
			break;
		}
		aim(1, u);
		units_in_strips(y);
	}
	empty(end, HIGH);
	return 1;
}

/* ---------- what is chosen ---------- */

ALSO(FIND) static void set_name(void)
{
	char b[256];
	if (one.is_folder)
		strcpy(b, one.name);
	else
		pretty_name(b, sizeof(b), one.name);
	set_lines(b, &f_bold, 3);
}


/* A file may be larger than a place in it can say */
ALSO(FIND) static __attribute__((noinline)) void sized(FSIZE_t n) { film.size = n > 0xfffff000 ? 0xfffff000 : (uint32_t)n; }

/* The film in the folder `scratch` that is on next: the one that was on last there; if that has ended, what follows it; or the first. Its name goes to
 * `to`. Returns how many there are */
ALSO(FIND) static int on_next(char *to)
{
	char was[256];
	int films = 0, best = FILMS;
	*to = 0;
	for (int round = 0; round < 2; round++) {
		DIR d;
		if (!is_there(f_opendir(&d, scratch)))
			break;
		while (next_one(&d)) {
			int i = 0;
			if (fno.fattrib & AM_DIR) {
				one.folders = 1;
				continue;
			}
			if (round) {
				if (name_cmp(fno.fname, was) > 0 && (!strcmp(to, was) || name_cmp(fno.fname, to) < 0))
					strcpy(to, fno.fname);
				continue;
			}
			films++;
			sized(fno.fsize);
			while (i < FILMS && places.of[i].film != film_id(fno.fname))
				i++;
			if (i < best || (best == FILMS && (!*to || name_cmp(fno.fname, to) < 0)))
				strcpy(to, fno.fname);
			best = i < best ? i : best;
		}
		f_closedir(&d);
		if (best == FILMS || places.of[best].at.at)
			break;
		strcpy(was, to);
	}
	return films;
}

static uint32_t from, far, best_at, best_n; /* the picture is looked for from here on, up to there; and the one with the most bytes so far */
static int chained, dark_ones;              /* it goes from one to the next; so many more are passed over */
#define FAR (1u << 20)
#define PLAIN (700 + film.w * film.h / 32)  /* bytes: a black picture has fewer, and any other with nothing in it */
#define DAWNS 25                            /* so many pictures later it is light */

/* Its first picture is one that can be shown. If none is found at once, that says nothing */
ALSO(FIND) static int shows(void)
{
	uint32_t at = film.first.at;
	for (int i = 0; i < 9; i++) {
		const uint8_t *p = have(at, 10);
		uint32_t size = le32(p + 4);
		if (kind(p) == PICTURE && size)
			return p[8] == 0xff && p[9] == 0xd8;
		at = kind(p) == HOLDER ? at + 12 : behind(at, size);
	}
	return 1;
}

/* The file is opened: the film's own, or that of the one that lies on top of a pile. 0 = there is no picture to be had */
ALSO(FIND) static int look_in(void)
{
	char name[256];
	strcpy(name, one.name);
	memset(&film, 0, sizeof(film));
	if (one.is_folder) {
		if (!reaches(file_dir, one.name))
			return 0;
		one.inside = on_next(name);
		one.plays = one.inside || one.folders;
		since = clock_ms();
		film.size = 0; /* which on_next() needs */
		if (!*name || strlen(scratch) + strlen(name) + 2 > sizeof(scratch))
			return 0;
		path_join(scratch, scratch, name);
		is_open = (uint8_t)is_there(f_open(&file, scratch, FA_READ));
	} else if (entry_of(nth)) {
		is_open = (uint8_t)f_found(&folder, &file);
	}
	if (!is_open)
		return 0;
	sized(f_size(&file));
	int is = film_open() && shows() && !failed;
	if (!one.is_folder)
		one.plays = is;
	if (!is)
		return 0;
	const struct spot *left = left_at(film_id(name));
	if (!one.is_folder) {
		one.whole = (int)(length_at(left ? left : &film.first) / 1000);
		one.begun = left ? (int)(picture_ms(left->n[PICTURE]) - LEFT_BACK) / 1000 : 0;
	}
	chained = left != 0;
	from = left ? left->at : film.first.at + (film.size - film.first.at) / 10;
	far = film.size - from < FAR ? film.size : from + FAR;
	best_n = 0;
	dark_ones = 0;
	return 1;
}

/* Goes on looking for a while. 1 = it is found, or there is none (shown_n) */
#define WAY 512 /* so many clusters at a time: FatFs reads a few sectors for that */
ALSO(FIND) static int search(void)
{
	const FATFS *fs = file.obj.fs;
	uint32_t is = (uint32_t)f_tell(&file), step = (uint32_t)WAY * fs->csize * 512, t0 = cycles();
	if (is < from && from - is > step) {
		failed |= f_lseek(&file, is / step * step + step) != FR_OK;
		return failed;
	}
	do {
		const uint8_t *p = have(from, 10);
		uint32_t size = le32(p + 4);
		if (from + 10 >= far || failed) {
			shown = best_at, shown_n = best_n;
			return 1;
		}
		if (is_picture(p, film.stream[PICTURE]) && p[8] == 0xff && p[9] == 0xd8 && size < film.size - from) {
			chained = 1;
			if (size > best_n)
				best_at = from + 8, best_n = size;
			if (size < PLAIN) {
				dark_ones = DAWNS;
			} else if (dark_ones-- <= 0) {
				shown = from + 8, shown_n = size;
				return 1;
			}
		} else if (kind(p) == DAMAGE || size > film.size - from) { /* it leads out of the file, or back */
			chained = 0;
		}
		from = !chained ? from + 1 : kind(p) == HOLDER ? from + 12 : behind(from, size);
	} while (cycles() - t0 < SLICE);
	return 0;
}

/* ---------- when nothing else is to be done: the picture moves ---------- */

#define AFTER 1200                /* ms without a button */
#define PREVIEW 8000              /* so long, once */
static uint32_t still_at, still_n; /* the picture that it began with, and to which it returns */
static uint32_t moved;            /* so many pictures ago */
static uint32_t onward;           /* the place in the file behind the last one that was passed: nobody goes back for it, as that takes long */
static int slow, was_moving;      /* slow: a button would have to wait for a picture from this storage */

/* To the picture that is due after t ms. 0 = it is this one still, -1 = there is none */
PART(JPEG) static int go_to(uint32_t t)
{
	HERE(JPEG);
	uint32_t n = ratio(t, film.rate, film.scale), t0 = cycles();
	int found = 0;
	while (moved < n && cycles() - t0 < SLICE) {
		uint32_t at = onward;
		const uint8_t *p = have(at, 12);
		uint32_t size = le32(p + 4);
		if (failed || at + 12 >= film.size || size > film.size - at || kind(p) == DAMAGE)
			return -1;
		onward = kind(p) == HOLDER ? at + 12 : behind(at, size);
		if (kind(p) != PICTURE)
			continue;
		moved++;
		if (size)
			shown = at + 8, shown_n = size, found = 1;
	}
	return found;
}

static void rest(void)
{
	uint32_t t = clock_ms() - since;
	if (light && !slow && !sounding() && t >= AFTER && t < AFTER + PREVIEW && !one.is_folder) {
		if (!was_moving)
			still_at = shown, still_n = shown_n, stood_still = stood[1], moved = 0, onward = behind(shown - 8, shown_n);
		was_moving = 1;
		if (!need(JPEG))
			return;
		int is = go_to(t - AFTER);
		if (is < 0)
			since -= AFTER + PREVIEW;
		else if (is || again)
			picture();
		return;
	}
	if (was_moving) { /* back to where it is left, or was to be */
		was_moving = 0;
		shown = still_at, shown_n = still_n, stood[1] = stood_still;
		again = 1;
	}
	if (again && (!light || !need(JPEG) || !picture()))
		plate();
}

/* ---------- the program ---------- */

/* What comes before a picture */
PART(FIND) static void find(void)
{
	HERE(FIND);
	uint32_t now = clock_ms();
	if (stage == FOLDER) {
		if (places_rev != store_rev) /* another card, which knows other films */
			places_read();
		if (look_through() && !once_more())
			arrived();
	} else if (stage == HEAD) {
		since = now;
		int is = look_in();
		if (key_inject) {
			shut();
			return;
		}
		if (once_more())
			return;
		if (ring && !one.plays) { /* it cannot follow by itself: on to the next one whose place is known, or else back to what has ended */
			int n = nth + 1;
			if (n > first + places_n)
				n = pass.before + 1, ring = 0;
			choose(n);
			return;
		}
		stage = is ? SEARCH : REST;
		since = clock_ms();
		plate(); /* now with how long it is */
		slow = since - now > 24; /* that were some six readings */
	} else if (search()) {
		stage = shown_n ? DAWN : ring ? NEXT : REST;
		fresh = 1;
		was_moving = 0;
		since = clock_ms();
		if (stage != DAWN)
			plate();
	}
}

/* The page has turned with the player: its picture is known, and its name gets other lines */
PART(FIND) static void lie(void)
{
	HERE(FIND);
	set_name();
	still.stale = again = 1;
	if (!light)
		plate();
}

static int key(int k);

/* The player is held in another way */
static void turn_to(int way)
{
	view = way;
	if (stage == TURN)
		key(KEY_PLAY);
	else if (stage != FOLDER && need(FIND))
		lie();
}

/* The picture of the chosen film comes out of the dark */
static void dawn(void)
{
	light += 4;
	if (need(JPEG) && picture() && light < 16)
		return;
	stage = ring ? NEXT : REST;
	since = clock_ms();
	if (light < 16)
		plate();
}

/* A film has ended, and the next one waits for its moment */
static void next_waits(void)
{
	if (clock_ms() - hand_t > ASLEEP) { /* whoever watched may have fallen asleep: the same as with Back. Then the light goes out, and later the player */
		key(KEY_BACK);
		return;
	}
	app_awake();
	if (clock_ms() - since >= WAITS)
		key(KEY_PLAY);
	else if (!light || !need(JPEG) || !picture())
		plate();
}

static void tick(void)
{
	look_around();
	if (stage == OVER)
		return;
	if (broke && stage != FOLDER)
		once_more();
	int way = turned(view);
	if (way != view)
		turn_to(way);
	flies = flies && all > 1 && keys_down();
	if (stage == FOLDER || stage == SEARCH || (stage == HEAD && !flies)) {
		if (need(FIND))
			find();
		if (eager && stage != FOLDER)
			key(KEY_PLAY);
	} else if (stage == DAWN) {
		dawn();
	} else if (stage == REST) {
		rest();
	} else if (stage == NEXT) {
		next_waits();
	} else if (stage == TURN) {
		if (clock_ms() - since >= TURNS)
			key(KEY_PLAY);
		else if (need(JPEG))
			picture();
	}
}

PART(FIND) static int answer(int k)
{
	HERE(FIND);
	int in = stage == TURN || stage == NEXT, by_itself = stage == NEXT && clock_ms() - since >= WAITS, ended = ring;
	if (k >= KEY_AGAIN)
		return again_here();
	ring = 0;
	if (k == KEY_BACK && !in && (ended || !*cwd))
		return ended; /* it was for the film, which has just ended */
	if (too_early(k) || stage == OVER)
		return 1;
	if (in) { /* it was to begin soon. Back: not so */
		k = stage == TURN && k != KEY_BACK ? KEY_PLAY : k;
		stage = REST;
		again = 1;
		if (k == KEY_BACK)
			return 1;
	}
	if (k == KEY_PLAY && !one.is_folder) {
		if (!in && light && film.w > film.h && view == UPRIGHT && !(places.how & TURNED)) {
			stage = TURN;
			since = clock_ms();
			return 1;
		}
		app_next = FROM_SHELF;
		app_page = (uint8_t)by_itself;
		if (app_alone(APP_VIDEOS))
			stage = OVER; /* the picture stays until the film is there */
		else
			app_next = app_page = 0;
	} else if (k == KEY_PLAY || k == KEY_BACK || k == KEY_NEXT || k == KEY_PREV || k == KEY_DOWN || k == KEY_MENU) {
		go(k);
	}
	return 1;
}

static int key(int k)
{
	if (k >= KEY_AGAIN)
		part_in = 0;
	tried = eager = 0;
	return !need(FIND) || answer(k);
}

/* The film that was on last is to be chosen. path: as the files know it */
ALSO(FIND) static void last_one(const char *path)
{
	if (!path)
		return;
	strncpy(scratch, path, 256);
	scratch[256] = 0;
	const char *name = path_name(scratch);
	if (!is_kind(VIDEOS, name))
		return;
	strcpy(file_name, name);
	path_up(scratch);
	strcpy(file_dir, scratch);
	if (!places.of[0].at.at) /* that has ended */
		moves = ONWARD;
}

/* Which folder, and what in it: where the last film is, or where somebody comes back to */
PART(FIND) static void where_to(int returns)
{
	HERE(FIND);
	int lies = UPRIGHT;
	if (app_page) { /* the film has ended */
		lies = app_page - 1;
		ring = 1;
		moves = ONWARD;
	}
	view = turned_begin(lies, returns);
	app_next = app_page = 0;
	colours();
	const char *last = places_read();
	if (!returns) {
		*file_name = 0;
		last_one(last);
	}
	look_where();
}

static int open(void)
{
	app_full = 1;
	if (!need(FIND))
		return 0;
	where_to(app_next || clock_ms() - hand_t > 2000); /* from a film, or after an alarm */
	begin();
	return 1;
}

static void close(void)
{
	shut();
	turned_end();
	stage = OVER;
}

APP_HEAD app_shelf = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 1 };
