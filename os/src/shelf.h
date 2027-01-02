/* A shelf: what is in a folder, one thing at a time and as large as the display. shelf.c has the films, bookshelf.c the books, and this is what both need:
 * what there is, in which order, how the buttons lead from one to the other, and how the name of what is chosen stands on the page.
 *
 * What is chosen is told at once, by its name on the dark. Its picture dawns as soon as no button is held.
 *
 * Who includes this says first:
 *
 *   KIND, kind_name       what stands there, as the lists know it (library.h), and what its page is called
 *   HEAP, mem             bytes of memory for the names of a folder while it is read; and the part of it that is free for a piece of a file after that
 *   FIND, PART_FILE, PART_AT, PART_MOST, PART_OF   its parts, see below: their numbers, their files, where they go, how large one may be, and their code
 *   WIDE, HIGH, left, SHOW(), DIMMED   if the page turns with the player: its size, the first column in the strip, how that gets to the display, and so much of
 *                         16 parts are dark because of something else */
#ifndef A02_SHELF_H
#define A02_SHELF_H
#include <string.h>
#include "app.h"
#include "ui.h"
#include "keys.h"
#include "library.h"
#include "player.h"
#include "fs.h"
#include "load.h"

/* It has more code than there is room for a program. So two parts of it take turns behind the rest. FIND is what looks for things and tells what is
 * chosen. To read one from the firmware image takes 15 ms. */
#ifdef SIM
int sim_part(void);
void sim_must(int, const char *);
#define PART(which) __attribute__((noinline))
#define ALSO(which)
#define CONST(which)
#define HERE(which) sim_must(part_in == which + 1, "a part of the shelf that is not there")
#else
#define PART(which) __attribute__((noinline, section(PART_OF #which))) /* a function that others call, */
#define ALSO(which) __attribute__((section(PART_OF #which)))           /* one for the part itself, */
#define CONST(which) __attribute__((section(PART_OF #which "_const"))) /* and its tables */
#define HERE(which) (void)0
#endif
static int part_in; /* the one that is there, + 1 */

/* 0 = it cannot be read: the program ends. */
static int need(int which)
{
	if (part_in == which + 1)
		return 1;
	part_in = 0;
	player_fill();
#ifdef SIM
	int ok = sim_part();
#else
	extern uint8_t PART_AT[], PART_MOST[];
	static char name[] = PART_FILE;
	name[7] = (char)('0' + which);
	int ok = load(name, PART_AT, (uint32_t)PART_MOST) != 0;
#endif
	player_fill();
	if (ok) {
		part_in = which + 1;
	} else {
		app_busy = APP_OVER;
		app_say("Can't open: try again");
	}
	return ok;
}

#ifndef WIDE
#define WIDE LCD_W
#define HIGH LCD_H
#define SHOW(y, w, h) lcd_blit(0, y, LCD_W, h, strip)
#define DIMMED 0
static int left;
#endif
#ifndef PICTURE_Y
#define PICTURE_Y 0               /* the picture begins in this row: 0 = under the title */
#endif

static BRIEF uint32_t heap[HEAP / 4];
static uint32_t mem_at, mem_n;    /* the place in the file that mem begins with, and how much is there */

/* What each of them has for itself: */
static void shut(void);           /* the file of what was chosen is closed */
PART(FIND) static void find(void); /* a little of what has to be done before there is a picture */
ALSO(FIND) static int on_next(char *to); /* what is on next in the folder `scratch`. Its name goes to `to`. Returns how many things are there */
ALSO(FIND) static void set_name(void); /* the name of what is chosen goes to its lines: set_lines() */
static int name_y(void);          /* in this row of the page they begin */
static void words(void);          /* what stands over the picture, or alone on the dark. The page may be wider than the strip: it begins with column `left` */

#define SLICE (10 * CYCLES_PER_MS) /* work at a time: the keys are looked at in between */

enum { FOLDER, HEAD, SEARCH, DAWN, REST, TURN, NEXT, OVER };
static int stage;
static uint32_t since;            /* when the last thing happened that the next one waits for */

/* ---------- the folder ---------- */

/* It is read once from its beginning to its end. That gives how many things there are, the number of the one that is looked for, and where the
 * entries of those next to it are. Meanwhile their names are in the heap, each behind its place: that one and those after it in one half,
 * those before it in the other, the closest first. What has no room there is farther away than all the others.
 *
 * A key is that place, whose lowest bits say which of the sources it is (library.h), 'd' for a folder or 'f', and the name. */
#define HALF (HEAP / 2)
#define KEY 5
#define WHERE 40
static uint32_t where[WHERE];     /* of number first + 1, first + 2 and so on */
static int first, places_n;
static int nth, all;              /* what is chosen is number so much of so many, from 1 on */
static struct {
	int before, all, place;
	struct half { int used, last, full; } half[2]; /* so many bytes are taken; the farthest name; 1 = others had no room */
} pass;
static char want[KEY + 256];      /* the key that is looked for; without a name it is the first of all */
static int moves;                 /* so many further on, once that is found; not beyond the last one: */
#define ONWARD 10000
static int eager;                 /* Play was pressed before the folder was read: it counts for what is chosen then */
static int ring;                  /* a film has ended. This is the next one, and it begins by itself */
static uint32_t letters;          /* not that one, but the first with this letter or a later one; */
#define SOUGHT ~0u                /* or one that sought(key) knows. Below 0: that is in another folder, and all begins anew there */
#ifndef sought
#define sought(key) 0
#endif
static int looks, most;           /* looks into folders inside others, and how many there may be until the end of the one that is looked into */
static int rich;                  /* of the folders beside those for this which have others in them, so many more had something than had nothing */
static int up;                    /* back from a folder: if there is only that one, it is passed over; 2: there was nothing in it, so it stays */
static uint32_t seen;             /* store_rev, when all this was read */
static DIR folder;
static int opened;                /* that of this place, + 1. To look up a path anew takes ten readings */

static struct {                   /* what is chosen: */
	char name[256];               /* in its folder */
	int is_folder;
	int inside, folders;          /* so many things are in that folder. folders: there are some, too */
	int plays;                    /* it is something for this player, or a folder with something in it */
	int begun, whole;             /* so far has it been seen, and how long it is */
	int lines;                    /* its name takes, */
	char *line[3];                /* and here they are */
	char text[3 * 64];
} one;

static const char *dir_of(uint32_t at) { return *cwd ? cwd : source(KIND, (int)(at & 3)); }

/* The path of a folder goes to `scratch`. 0 = it is longer than the player takes: nobody can go into that one */
ALSO(FIND) static int reaches(const char *dir, const char *name)
{
	if (strlen(dir) + strlen(name) + 2 > sizeof(cwd))
		return 0;
	path_join(scratch, dir, name);
	return 1;
}

/* A button is not kept waiting while a file or a folder is looked into: that begins again after it, if it is still wanted then */
static int pressed(void)
{
	int was = keys_hold;
	if (!key_inject)
		key_inject = (uint32_t)keys_poll();
	keys_hold = (uint8_t)was; /* Play held is still to mean what it does */
	return key_inject != 0;
}

static uint8_t broke, tried;      /* the storage has not answered: that may happen once, and then all is read again. So often since the last button */
static int is_there(int r)
{
	broke |= r != FR_OK && r != FR_NO_PATH && r != FR_NO_FILE;
	return r == FR_OK;
}

/* The next entry that counts, as from next_entry(). There may be a thousand others before it. 0: that was all, or a button is pressed */
static uint32_t entry_at;         /* where it begins */
ALSO(FIND) static int next_one(DIR *d)
{
	while (!pressed()) {
		entry_at = d->dptr;
		if (!is_there(f_readdir(d, &fno)) || !*fno.fname)
			break;
		wdt_feed();
		player_fill();
		if (belongs(d, KIND))
			return 1;
	}
	return 0;
}

ALSO(FIND) static int item(const char *key) { return (int)strlen(key + KEY) + KEY + 1; }

ALSO(FIND) static int order(const char *a, const char *b)
{
	int d = a[4] - b[4];
	d = d ? d : name_cmp(a + KEY, b + KEY);
	return d ? d : (a[0] & 3) - (b[0] & 3);
}

/* For Next and Previous among many: its first letter. All numbers are one, as 10 comes after 9 */
ALSO(FIND) static uint32_t letter(const char *key)
{
	const char *s = key + KEY;
	uint32_t c = g_letter(&s);
	return (uint32_t)key[4] << 24 | (c - '0' < 10 ? '0' : c);
}

ALSO(FIND) static void make_key(char *key, uint32_t at)
{
	memcpy(key, &at, 4);
	key[4] = fno.fattrib & AM_DIR ? 'd' : 'f';
	strcpy(key + KEY, fno.fname);
}

/* The one that is looked for is this. 0: the first of all */
ALSO(FIND) static void look_for(int kind, int place, const char *name)
{
	uint32_t at = (uint32_t)place;
	memcpy(want, &at, 4);
	want[4] = (char)kind;
	strcpy(want + KEY, name);
	pass.place = -2;
}

/* side: 0 = it is the one that is looked for or comes after it, 1 = before it */
ALSO(FIND) static void put_name(int side, const char *key)
{
	char *list = (char *)heap + side * HALF;
	struct half *half = &pass.half[side];
	int n = item(key), to = 0, last = 0, end;
	if (half->full && (order(list + half->last, key) < 0) != side)
		return;
	for (; to < half->used && (order(list + to, key) < 0) != side; to += item(list + to))
		last = to;
	end = to;
	if (to + n <= HALF) {
		last = to;
		for (; end < half->used && end + item(list + end) + n <= HALF; end += item(list + end))
			last = end + n;
		memmove(list + to + n, list + to, (size_t)(end - to));
		memcpy(list + to, key, (size_t)n);
		half->full |= end < half->used;
		end += n;
	} else {
		half->full = 1;
	}
	half->used = end;
	half->last = last;
}

/* 1 = there is something in the folder that next_one(from) has just found, or in one inside it, or in one inside that; -1 = not all of that was looked at. Each
 * look takes 2 ms or more, and some cards have hundreds of folders with music: so what lies deeper gets only so many, and one folder at the top not more than
 * its share */
#define LOOKS 120
#define SHARE 40
ALSO(FIND) static int holds_some(DIR *from, int deep)
{
	DIR d;
	FIL f;
	int found = 0;
	if (deep < 2 && looks >= most)
		return -1;
	looks += deep < 2;
	int any = f_found(from, &f);
	d.obj = f.obj;
	if (!is_there(f.err) || !any || !is_there(f_goto(&d, 0)))
		return 0;
	while (found < 1 && next_one(&d)) {
		int is = !(fno.fattrib & AM_DIR) ? 1 : deep ? holds_some(&d, deep - 1) : 0;
		found = is ? is : found;
	}
	return found;
}

static int open_place(int place)
{
	const char *path = dir_of((uint32_t)place);
	opened = HAS(store_of(path)) && is_there(f_opendir(&folder, path)) ? place + 1 : 0;
	return opened;
}

ALSO(FIND) static int next_place(void)
{
	while (++pass.place < (*cwd ? 1 : SOURCES))
		if (open_place(pass.place))
			return 1;
	return 0;
}

/* What holds_some() said after so many looks into a folder beside those for this: does that one belong on the shelf? */
ALSO(FIND) static int counts(int is, int looked)
{
	if (is < 0) /* nothing in its whole share: then it has none. Once all looks are used it counts as what most of those before it were */
		return looked < SHARE && rich >= 0;
	if (looked)
		rich += 2 * is - 1;
	return is;
}

static char best[KEY + 256]; /* the first of those that begin with the letter that is looked for */

/* This one goes to its place among those that are close to the wanted one. 0 = all begins anew: sought() */
ALSO(FIND) static int sort_in(const char *key)
{
	if (letters) {
		int is = letters == SOUGHT ? sought(key) : letter(key) >= letters && (!best[4] || order(key, best) < 0);
		if (is > 0)
			memcpy(best, key, (size_t)item(key));
		return is >= 0;
	}
	int side = order(key, want) < 0;
	pass.all++;
	pass.before += side;
	put_name(side, key);
	return 1;
}

/* 1 = all of it is known */
ALSO(FIND) static int look_through(void)
{
	uint32_t t0 = cycles();
	if (pass.place == -2) {
		memset(&pass, 0, sizeof(pass));
		pass.place = -1;
		*best = best[4] = 0;
		looks = rich = 0;
		broke = 0;
		seen = store_rev;
		if (!next_place())
			return 1;
	}
	do {
		if (!next_one(&folder)) {
			if (key_inject)
				return 0;
			if (next_place())
				continue;
			if (!letters)
				return 1;
			letters = 0; /* and now what is around that */
			memcpy(want, best, sizeof(want));
			pass.place = -2;
			return 0;
		}
		char key[KEY + 256];
		uint32_t at = entry_at;
		make_key(key, at | (uint32_t)pass.place);
		if (key[4] == 'd' && !*cwd && pass.place & 1) { /* beside the folders for this */
			int before = looks;
			most = before + SHARE < LOOKS ? before + SHARE : LOOKS;
			int is = same_name(key + KEY, kind_name) ? 0 : holds_some(&folder, 2);
			if (key_inject) { /* this one once more */
				f_goto(&folder, at);
				looks = before;
				return 0;
			}
			if (!counts(is, looks - before))
				continue;
		}
		if (!sort_in(key))
			return 0;
	} while (cycles() - t0 < SLICE);
	return 0;
}

/* The whole folder was looked through. Returns the number of what is to be chosen now; nth is that of what was looked for */
ALSO(FIND) static int looked_through(void)
{
	places_n = 0;
	for (int side = 1; side >= 0; side--) { /* the closest ones: at most so many of them */
		int n = 0, most = side ? WHERE / 2 : WHERE - places_n;
		const char *list = (char *)heap + side * HALF;
		for (int at = 0; at < pass.half[side].used && n < most; at += item(list + at), n++) {
			if (side)
				memmove(where + 1, where, (size_t)n * 4);
			memcpy(side ? where : where + places_n + n, list + at, 4);
		}
		if (side)
			first = pass.before - n;
		places_n += n;
	}
	all = pass.all;
	nth = pass.before + 1;
	if (nth > all)
		nth = all;
	int n = nth;
	if (moves == ONWARD) {
		ring &= n < all; /* that was the last one */
		n += n < all;
	} else if (moves && all) {
		n = ((n - 1 + moves) % all + all) % all + 1;
	}
	moves = 0;
	return n;
}

/* The entry of number n, by its place: it is in fno then, and `folder` stands behind it. 0 = its place is not known. Once a storage has not answered, a
 * folder that was open counts no longer: it is opened again */
ALSO(FIND) static int entry_of(int n)
{
	uint32_t i = (uint32_t)(n - 1 - first), at = i < (uint32_t)places_n ? where[i] : 0;
	int place = (int)(at & 3), is = 0;
	for (int anew = opened != place + 1; i < (uint32_t)places_n && !is && anew < 2; anew++)
		is = (!anew || open_place(place)) && f_goto(&folder, at & ~31u) == FR_OK && next_entry(&folder, KIND);
	return is;
}

/* Where the storage has failed all of it is read once more, three times at most */
static int once_more(void)
{
	if (!broke || tried > 2)
		return 0;
	tried++;
	shut();
	stage = FOLDER;
	pass.place = -2;
	return 1;
}

/* ---------- on the display ---------- */

static int light;                 /* so much of the picture is to be seen: 0 to 16 */
static int again;                 /* what stands over it has changed */
static int flies;                 /* a button is held, and one after the other goes by, if there is another */
static struct theme page;         /* the colors here: always light on dark, or a picture would be in glare */

#define LINE_H 17
#define PILE_Y 28                 /* a pile's picture begins here, below the edges of two others */

/* The page's own color in row y */
static uint16_t ground(int y) { return g_mix(page.bg, page.bg2, y * 16 / HIGH); }

/* So much of 16 parts of the picture is covered in row y: behind the title and the words it is nearly dark, and less so with every row */
static int veil(int y)
{
	int top = PICTURE_Y ? 0 : 32 - y, low = y - name_y() + 15, k = top > low ? top : low;
	return k < 0 ? 0 : k > 13 ? 13 : k;
}

/* The number of the one that is chosen, as large as there is room for, up to twice: who holds a button reads it while it changes. First it is
 * drawn as it is, to where a piece of a file would be */
static int large_w, large_step;
PART(FIND) static void large(void)
{
	char b[TR_ROOM], c[16];
	for (int i = 0; i < 2; i++) { /* the last one says how large all of them are */
		num_str(c, (uint32_t)(i ? nth : all));
		tr_put(b, "_ of _", c);
		num_str(c, (uint32_t)all);
		tr_put(b, b, c);
		large_w = g_width(&f_bold, b) + 2;
		if (!i)
			large_step = large_w * 256 / 116 > 128 ? large_w * 256 / 116 : 128;
	}
	g_strip(0, LCD_W, 0, STRIP_H);
	memset(strip, 0, sizeof(strip));
	g_text(&f_bold, 1, 0, b, 0xffff);
	mem_n = 0;
	for (int i = 0; i < LCD_W * STRIP_H; i++)
		mem[i] = (uint8_t)(strip[i] >> 5 & 63);
}

/* and then it goes to the page, its middle in row y */
PART(FIND) static void put_large(int y)
{
	int step = large_step, w = large_w * 256 / step;
	for (int v = g_y0; v < g_y1; v++) {
		int b = (v - y) * step + STRIP_H * 128;
		if (b < 0 || b >= (STRIP_H - 1) * 256)
			continue;
		uint16_t *to = g_line(v);
		for (int x = 0; x < w; x++) {
			int a = x * step, fa = a & 255, fb = b & 255, at = (WIDE - w) / 2 + x - left;
			const uint8_t *p = mem + (b >> 8) * LCD_W + (a >> 8);
			int k = ((p[0] * (256 - fa) + p[1] * fa) * (256 - fb) + (p[LCD_W] * (256 - fa) + p[LCD_W + 1] * fa) * fb) >> 17; /* 0 to 31 */
			k = k * 2 - 24; /* with edges as sharp as those of the small one */
			if (k > 0 && (unsigned)at < LCD_W)
				to[at] = g_mix(to[at], T->accent, k > 16 ? 16 : k);
		}
	}
}

/* These rows of the picture are in the strip. They get what is over them, and go to the display */
static void send(int y, int h)
{
	const struct theme *was = T;
	int pile = one.is_folder, from = pile ? PILE_Y : PICTURE_Y, w = WIDE - left < LCD_W ? WIDE - left : LCD_W;
	T = &page;
	g_strip(0, w, y, h);
	for (int i = 0; i < h; i++) {
		int v = y + i, k = 16 - light * (16 - veil(v)) / 16, dark = DIMMED;
		uint16_t *p = strip + i * LCD_W, behind = ground(v);
		k = k > dark ? k : dark;
		if (v < from)
			k = 16;
		for (int x = 0; k && x < w; x++)
			p[x] = k < 16 ? g_mix(p[x], behind, k) : behind;
		for (int x = 0; from && v >= from && v < from + 7 && x < 7; x++) {
			int in = g_corner(7, x, v - from), last = WIDE - 1 - x - left;
			if (!left)
				p[x] = g_mix(behind, p[x], in);
			if (last < w)
				p[last] = g_mix(behind, p[last], in);
		}
	}
	if (pile && light) {
		g_only(0, 0, w, PILE_Y);
		g_rrect(18 - left, PILE_Y - 8, WIDE - 36, 20, 5, g_mix(ground(20), page.dim, 4 * light / 16));
		g_rrect(10 - left, PILE_Y - 4, WIDE - 20, 20, 5, g_mix(ground(20), page.dim, 8 * light / 16));
		g_only(0, 0, LCD_W, LCD_H);
	}
	words();
	if (!left)
		shelf_message();
	T = was;
	SHOW(y, w, h);
	player_fill();
}

/* These rows have nothing of a picture. */
static void empty(int y, int end)
{
	for (int h; y < end; y += h) {
		h = end - y < STRIP_H ? end - y : STRIP_H;
		for (left = 0; left < WIDE; left += LCD_W) {
			memset(strip, 0, sizeof(strip));
			send(y, h);
		}
	}
	left = 0;
}

/* The page without a picture: at once */
static void plate(void)
{
	light = again = 0;
	if (flies)
		large();
	empty(0, HIGH);
}

/* ---------- what is chosen ---------- */

/* Its name in lines, as few as there have to be. What has no room in the last one fades out: then, or if a word is torn, this returns 0 */
static int set_lines(const char *s, const struct font *f, int most)
{
	char *to = one.text;
	int fits = 1;
	one.lines = 0;
	while (*s && one.lines < most) {
		const char *e = s, *cut = 0, *p;
		while (*e) {
			p = e;
			g_next(&p);
			if (g_part(f, s, p) > WIDE - 12)
				break;
			e = p;
			if (*e && ui_ends(e))
				cut = e;
		}
		if (*e == ' ')
			cut = e;
		fits &= !*e || (cut && one.lines < most - 1);
		if (*e && cut)
			e = cut;
		if (one.lines == most - 1)
			e = s + strlen(s);
		if (to + (e - s) + 1 > one.text + sizeof(one.text)) { /* never cut a character in half */
			e = s + (one.text + sizeof(one.text) - 1 - to);
			while (e > s && (*e & 0xc0) == 0x80)
				e--;
		}
		one.line[one.lines++] = to;
		memcpy(to, s, (size_t)(e - s));
		to += e - s;
		*to++ = 0;
		s = e;
		while (*s == ' ')
			s++;
	}
	return fits;
}

/* Number n is chosen, and told at once */
ALSO(FIND) static void choose(int n)
{
	shut();
	if (!entry_of(n)) { /* the storage does not answer, or somebody has changed the folder meanwhile */
		if (all) /* the one from before is looked for once more, and then it goes on from there as far as it was to go now */
			moves = n - nth, pass.place = -2, stage = FOLDER;
		return;
	}
	nth = n;
	uint32_t at = where[nth - 1 - first];
	make_key(want, at);
	strcpy(one.name, fno.fname);
	one.is_folder = (fno.fattrib & AM_DIR) != 0;
	one.inside = one.folders = one.begun = one.whole = 0;
	one.plays = 1;
	strcpy(file_dir, dir_of(at)); /* so it is there again after an alarm */
	strcpy(file_name, one.name);
	set_name();
	stage = HEAD; /* before it is drawn: perhaps it has a picture, and then its sign would only flash up */
	plate();
	since = clock_ms();
}

/* ---------- the program ---------- */

static void leave(void)
{
	stage = OVER;
	app_busy = APP_OVER;
}

/* All of the folder is known. */
PART(FIND) static void go(int k);
ALSO(FIND) static void arrived(void)
{
	int n = looked_through();
	if (!all && *cwd) { /* nothing is in it, or it is gone, with its card perhaps */
		go(KEY_BACK);
		up = 2;
		return;
	}
	if (!all) {
		leave();
		return;
	}
	choose(n);
	int only = all == 1 && one.is_folder && !*cwd, back = up; /* nothing to choose from */
	up = 0;
	if (only && back == 1)
		leave();
	else if (only && !back)
		go(KEY_PLAY);
}

/* What is to be seen first is right already, if that is soon known. */
PART(FIND) static void begin(void)
{
	HERE(FIND);
	for (uint32_t t = clock_ms(); stage == FOLDER && !key_inject && clock_ms() - t < 150;) {
		find();
		wdt_feed();
	}
}

/* Play while the folder is still read. Mostly it is known at once what is chosen. 1 = it is not: then it counts as soon as it is */
ALSO(FIND) static int too_early(int k)
{
	if (stage == FOLDER && k == KEY_PLAY)
		begin();
	eager = stage == FOLDER && k == KEY_PLAY;
	return eager;
}

static void scene(void)
{
	again = 1;
	ui_ways = all > 1;
}

/* To the next one, or the one before */
ALSO(FIND) static void step(int k)
{
	static uint32_t last;
	static int runs, key;
	char other[KEY + 256];
	uint32_t now = clock_ms();
	int d = k == KEY_MENU || k == KEY_PREV ? -1 : 1, by = 1;
	runs = k == key && now - last < 160 ? runs + 1 : 0;
	key = k, last = now;
	flies = runs > 0;
	if (stage == FOLDER || all < 2) {
		moves += stage == FOLDER ? d : 0;
		return;
	}
	if ((k == KEY_NEXT || k == KEY_PREV) && all > MOST_TILES) { /* to where another letter begins, as in the long lists */
		memcpy(other, want, sizeof(other));
		if (d < 0 && nth > 1 && entry_of(nth - 1))
			make_key(other, 0);
		stage = FOLDER;
		look_for(d < 0 && nth == 1 ? 127 : 0, 0, "");
		letters = d < 0 && nth == 1 ? 0 : letter(other) + (d > 0);
		return;
	}
	if (runs > 12 && all > 12) /* held for 1.5 s: larger steps */
		by = 6;
	int to = nth + d * by, end = d < 0 ? 1 : all;
	if (to < 1 || to > all) /* around the end, but only from there */
		to = nth != end ? end : all + 1 - end;
	if (to > first && to <= first + places_n) {
		choose(to);
		return;
	}
	stage = FOLDER; /* farther away than what is known */
	int edge = d < 0 ? first + 1 : first + places_n;
	if (to == 1 || to == all || !entry_of(edge)) {
		look_for(to == 1 ? 0 : 127, 0, "");
	} else {
		make_key(other, where[edge - 1 - first]);
		look_for(other[4], other[0] & 3, other + KEY);
		moves = to - edge;
	}
}

/* Into a folder and out of it, or to the next one */
PART(FIND) static void go(int k)
{
	HERE(FIND);
	if (k != KEY_PLAY && k != KEY_BACK) {
		step(k);
		return;
	}
	if (k == KEY_PLAY && !reaches(file_dir, one.name)) {
		app_say("Name too long");
		return;
	}
	letters = 0, moves = 0;
	stage = FOLDER;
	if (k == KEY_PLAY) {
		strcpy(cwd, scratch);
		look_for('f', 0, "");
		broke = 0;
		int n = on_next(want + KEY);
		if (!(broke ? on_next(want + KEY) : n))
			want[4] = 0;
		return;
	}
	int place = 0;
	strcpy(scratch, path_name(cwd));
	path_up(cwd);
	for (int s = 0; s < SOURCES; s++)
		if (same_name(cwd, source(KIND, s)))
			place = s, *cwd = 0;
	up = 1;
	look_for('d', place, scratch);
}

/* Now playing has been over it: nothing is left in memory of what is made here, and the folder may be another one */
ALSO(FIND) static int again_here(void)
{
	shut();
	stage = FOLDER;
	pass.place = -2;
	app_full = 1; /* app_aside() has taken that back */
	begin();
	return 1;
}

/* Which folder, and what in it: file_name in file_dir, or the first thing of all if there is no name */
ALSO(FIND) static void look_where(void)
{
	int place = 0, top = 0;
	*cwd = 0;
	for (int s = 0; s < SOURCES; s++)
		if (same_name(file_dir, source(KIND, s)))
			place = s, top = 1;
	look_for(!*file_name ? 0 : is_kind(KIND, file_name) ? 'f' : 'd', place, file_name);
	if (*file_name && !top)
		strcpy(cwd, file_dir);
	stage = FOLDER;
}

ALSO(FIND) static void colours(void)
{
	page = *T;
	if (on_paper()) {
		page.bg = page.bg2 = T->text, page.text = T->bg;
		page.dim = g_mix(page.text, page.bg, 5), page.line = page.surface = g_mix(page.bg, page.text, 5);
	}
	page.dim = g_mix(page.dim, page.text, 4); /* there may be snow behind it */
}

/* A card has come or gone: all is read again, and nothing begins by itself then */
static void look_around(void)
{
	if (seen == store_rev || stage == FOLDER || stage == OVER)
		return;
	stage = FOLDER;
	pass.place = -2;
	ring = eager = 0;
	shut();
}

#endif
