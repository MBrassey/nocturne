/* Library of a large collection: finds music by artist, album, genre and title, and by typing a few letters. See app.h, and docs/dev/library.md.
 *
 * The small one (libapp.c) has its tables in memory, and that is good for some thousand songs. Here they lie in files on the card
 * (bigtabs.h), sorted, and what is on show is a small part of them: a page of a million songs opens as quickly as one of ten. The two open
 * each other: the small one this, when there are more songs than it is good for and the card can be written; this one the small one, when
 * the card is gone or has only a few. */
#include <stddef.h>
#include <string.h>
#include "app.h"
#include "air.h"
#include "ui.h"
#include "keys.h"
#include "library.h"
#include "fs.h"
#include "player.h"
#include "settings.h"
#include "codec.h"
#include "fed.h"
#include "load.h"
#include "bits.h"
#include "lists.h"
#include "style.h"

/* The program is larger than its place in memory. Four parts of it take turns there, behind what is always needed: one for its pages, one that
 * goes through all folders and reads the names of songs, one that makes the tables, and one that brings new songs into those that are there.
 * They do not use each other: the linker makes sure.
 * Nor may what they call bring in another one, as they have to be there when it is done (tools/test_parts.py). */
enum { PAGE, TAGS, MAKE, JOIN };
static uint8_t part_in; /* the one that is there, + 1 */
#ifdef SIM
void sim_must(int ok, const char *what);
int sim_part(void);
#define PART(which) __attribute__((noinline))
#define ALSO(which)
#define WORDS(which)
static int here(int which)
{
	sim_must(part_in == which + 1, "a part of the Library that is not there");
	return which;
}
static void still_here(int *which) { here(*which); }
#define HERE(which) __attribute__((cleanup(still_here))) int is_here = here(which) /* when it begins, and when it is done */
#else
#define PART(which) __attribute__((noinline, section(".bigapp_" #which))) /* a function that others call, */
#define ALSO(which) __attribute__((section(".bigapp_" #which)))           /* one for the part itself, */
#define WORDS(which) __attribute__((section(".bigapp_" #which ".words"))) /* and what only the part reads */
#define HERE(which) (void)0
#endif

#include "libtags.h"
#include "bigtabs.h"

enum { FIND = BAND, MAIN, ALL, MIXED }; /* what a page may show, besides ARTIST, ALBUM, GENRE and TITLE; and two rows that play */
#define LINES 5
#define NEVER 16 /* so many places that nobody can read are remembered */
#define LIST_Y (ROW_Y0 - GLOW) /* from here on a list is drawn: its light shines upwards, too */

struct view {
	uint8_t kind;    /* of its entries */
	uint8_t by;      /* the table with its songs (bigtabs.h).. */
	uint8_t fixed;   /* ..which are alike in so many of the names it is sorted by: those of.. */
	uint8_t called;  /* it is called like this one of them: what was chosen, though that may have led on to the only thing in it */
	uint8_t old;     /* the tables are others now: find_again() */
	uint32_t of;     /* ..this one (its note) */
	int sel, top;    /* in FIND sel is -1 while letters are chosen */
	uint32_t on;     /* the song of the highlighted entry; 0 = a row of our own */
	uint32_t first;  /* there its songs begin.. */
	int songs;       /* ..and so many they are */
	uint32_t from;   /* the same for its entries.. */
	int n;
	uint8_t table;   /* ..which are in this table */
};

/* Nearly all variables: one behind the other they are reached with less code */
static struct {
	struct view *v;          /* the one that is asked for */
	const struct view *seen; /* the one on show */
	uint32_t ntyped, cur;    /* searching: how many letters, and the one that is highlighted */
	uint8_t chapters;        /* rows of the first page: 4, or with Genres 5 */
	uint8_t runs;            /* the last line is too long, and runs */
	uint8_t jumped;          /* it begins another letter: that is to be shown large */
	uint8_t shuffled;
	int due;                 /* from this line on something else is to be seen now */
	int total;               /* rows */
	int glide;               /* the highlight slides */
	int slow;                /* nothing here takes that long: libpage.h */
	int scrolled;            /* the last line runs: so far */
	int many;                /* song_at() */
	uint32_t began, lost_t;  /* the last tick(), and the one that had to open the files again */
	uint32_t key_t;          /* the last picture */
	uint32_t times;          /* so often a key was repeated */
	uint32_t revision;
	int left;                /* what is to be played (lists.h): so many songs are still missing in `queue`; the next one: `next` */
	uint32_t next, step;
	struct view plays;       /* of this page */
	struct found {           /* what Search has found in each of the four: */
		uint32_t from, n;    /* words that begin like this.. */
		uint32_t seen;       /* ..so many of them have been looked at.. */
		uint32_t rows;       /* ..and so many names there are among these */
		uint32_t row, at;    /* the word of this row is this one */
	} found[TITLE + 1];
	struct note note;        /* of the song read last */
	uint8_t does, begun;     /* what goes on beside the pages: work(); it has begun */
	uint8_t walked, made;    /* how that ended */
	uint8_t whole;           /* the walk through all folders was over */
	uint8_t lists_in, walk;  /* which of the files is in use: lists_file(), walk_file() */
	uint8_t anew;            /* the old tables are of no use for the new ones */
	uint8_t full;            /* there is no room for other tables; 2 = the card takes nothing */
	uint8_t lost;            /* the tables that are in use could not be opened again: so often, 4 = or more. Then only once a second */
	uint8_t hurt, healed;    /* there is no such song: something in the files is not as it was written. Once they are made anew then */
	uint8_t singly;          /* the card took long for what was written: so many sectors go one by one */
	uint8_t tries;           /* so often that failed */
	uint8_t sickly, nevers;  /* reading has failed so often in a row.. */
	uint32_t sick;           /* ..at this song, or at this place in a folder. So many others nobody can read: */
	uint32_t never[NEVER];
	uint32_t furthest;       /* this entry of the walk was reached before that */
	uint32_t unread;         /* song.unread, as it was then */
	uint32_t songs, folders, sum; /* what it has found */
	uint32_t percent;        /* PERCENT and so much of the tables that is made */
	uint8_t counts;          /* what Search has found has not been counted yet */
	uint32_t shown;          /* so many songs, or PERCENT and how many, the last line speaks of.. */
	uint32_t shown_t;        /* ..since then */
	struct excerpt lists, notes;
	FIL list_file, note_file, queue;
	uint8_t can[32];         /* the letters that may come next */
	struct view view[7];     /* what is on show, and what it was opened from */
	uint8_t typed[12];
	struct row {
		int is;              /* 0, or one of our own: that leads to -2 - this; -1 = nothing */
		int at;              /* the row it is, or -1 */
		uint32_t song;       /* the note of its first song */
		int count, kind;
		const struct icon *icon;
		char label[NAME], more[NAME / 2];
	} row[LINES];            /* row i is in row[i % LINES] */
	char title[NAME];        /* the last byte of these three is always 0 */
} my;

/* What the walk through all folders has in memory, or whoever makes the tables: never both */
static uint8_t pool[sizeof(void *) > 4 ? 10240 : 9216] __attribute__((aligned(8)));

/* A part comes from the image, or the constants of the whole program, for which there is no room beside its code (link.ld) */
#define CONSTANTS ('W' - '0')
static __attribute__((noipa)) int part(int which)
{
	if (part_in == which + 1)
		return 1;
	part_in = 0;
	my.lists.have = my.notes.have = 0;
	player_fill();
#ifdef SIM
	if (!sim_part())
		return 0;
	memset(strip, 0x55, sizeof(strip));
#else
	extern uint8_t bigapp_part[], __bigapp_part_most[], bigapp_words[], __bigapp_words_most[];
	static char name[] = "NOCLARG0APP";
	name[7] = (char)('0' + which);
	int there = which == CONSTANTS ? load_by_strip(name, bigapp_words, (uint32_t)__bigapp_words_most)
	                               : load(name, bigapp_part, (uint32_t)__bigapp_part_most) != 0;
	if (!there)
		return 0;
#endif
	player_fill();
	part_in = (uint8_t)(which + 1);
	return 1;
}

/* Is there time to go on? Buttons are not kept waiting; nor is the player, which has to be back before the end of a song has been heard */
static int early(void) { return clock_ms() - my.began < 30; }

#ifdef SIM
#include <stdio.h>
#include <stdlib.h>
static int files_read;
static void progress(int more);
#define COUNT(n) files_read += (n)
#define PROGRESS(more) progress(more)
#else
#define COUNT(n)
#define PROGRESS(more)
#endif

#include "bigread.h"

static const char unknown[] = "Unknown";
#include "libname.h"

/* How the walk ended (bigwalk.h) */
enum { FAILED, SAME, OTHERS, SOME };
enum { NEW = 1, SPARE }; /* added to my.lists_in: the file for new tables, and the one that is needed beside it */
enum { MADE = 1, TURNS }; /* and how the tables: TURNS = it is the turn of the other one that makes them */
enum { REST, WALKS, MAKES, JOINS }; /* what goes on beside the pages: work() */
#define PERCENT (1u << 31) /* more than any number of songs */
#define FIRST ((uint32_t)LARGE_FROM / 4) /* songs: as soon as so many are known there are tables of them, and then again when they are eight times as many */
#include "bigwalk.h"
#include "bigout.h"
#include "bigmake.h"
#include "bigjoin.h"

/* ---------- what is on show ---------- */

/* Rows of our own before the entries */
static int own_rows(const struct view *v) { return v->kind == MAIN ? my.chapters : !ix.songs || v->kind == FIND ? 0 : v->kind == TITLE ? 2 : v->fixed ? 3 : 0; }

#define INSIDE(v) (v)->fixed
#define SLOW 1
#define FINDING (!ix.whole || my.does > WALKS || my.full)
#define FULL 0
static const char *still(char *room)
{
	if (my.full && !my.does)
		return my.full > 1 ? no_place() : "The card is full";
	if (!my.shown)
		return "Still finding songs";
	tr_num(room, my.shown & PERCENT ? "Sorting: _%" : "Songs so far: _", my.shown & ~PERCENT);
	return room;
}
/* Is there more on the page than rows? */
static int special(void)
{
	const struct view *v = my.seen;
	return v->sel < 0 || (v->kind == MAIN ? my.chapters < LINES && ix.whole : my.total && my.total < LINES);
}
#include "libpage.h"

static void be_ready(void)
{
	if (special())
		part(PAGE);
}

static void draw(int y)
{
	be_ready();
	app_draw(y, LCD_H - y);
	my.lists.have = my.notes.have = 0; /* the same memory */
}

/* Draws the screen from y on, now or in the next tick() */
static void paint(int y)
{
	my.due = least(my.due, y);
	if (clock_ms() - my.began > 10)
		return;
	draw(my.due);
	my.due = my.glide ? LIST_Y : LCD_H;
	my.key_t = clock_ms();
}

/* Finds the entries of a page: what its song has in common with all others that belong there. 0 = there are none (any more) */
PART(PAGE) static int range(struct view *v)
{
	uint8_t key[16];
	HERE(PAGE);
	uint32_t lo = 0, hi = ix.t[v->by].n, n = 3u * v->fixed;
	v->songs = v->n = 0;
	if (!hi)
		return 0;
	if (n) {
		if (!song_entry(key, v->by, v->of, n))
			return 0;
		lo = edge(v->by, 0, hi, 0, key, n, 0);
		hi = edge(v->by, lo, hi, 0, key, n, 1);
	}
	v->first = lo;
	v->songs = (int)(hi - lo);
	v->table = v->by;
	if (v->kind != TITLE) {
		int t = v->table = (uint8_t)(v->by + 1 + v->fixed);
		uint32_t all = ix.t[t].n - 1; /* the last one is only the end */
		lo = edge4(t, 0, all, 4, lo, 0);
		hi = edge4(t, lo, all, 4, hi, 0);
	}
	v->from = lo;
	v->n = (int)(hi - lo);
	return v->songs > 0;
}

/* The tables are others now: the entry that was highlighted has another place, or is gone. Then its row stays */
PART(PAGE) static void find_again(struct view *v)
{
	uint8_t key[16];
	int own = own_rows(v), above = v->sel - v->top, t = v->by;
	uint32_t n = v->kind != TITLE ? 3u * (v->fixed + 1u) : t == TITLES ? 5 : t == BY_ALBUM ? 8 : t == BY_ARTIST ? 11 : 14, e;
	HERE(PAGE);
	if (v->kind > TITLE || v->sel < own || !song_entry(key, t, v->on, n))
		return;
	if (t == TITLES) {
		e = big3(key + 2);
	} else {
		e = edge(t, 0, ix.t[t].n, 0, key, n, 0);
		if (v->kind != TITLE)
			e = edge4(v->table, 0, ix.t[v->table].n - 1, 4, e, 0);
	}
	v->sel = own + (int)(e - v->from);
	v->top = v->sel - above;
}

/* ---------- Search ---------- */

/* Looks for the words that begin with the letters that were typed */
PART(PAGE) static void search(void)
{
	uint8_t key[1 + sizeof(my.typed)];
	HERE(PAGE);
	memcpy(key + 1, my.typed, sizeof(my.typed));
	memcpy(my.can, ix.can, sizeof(my.can));
	if (my.ntyped)
		memset(my.can, 0, sizeof(my.can));
	for (int k = ARTIST; k <= TITLE; k++) {
		int t = IN_ARTISTS + k;
		struct found *f = &my.found[k];
		uint32_t all = my.ntyped ? ix.t[t].n : 0;
		key[0] = (uint8_t)k;
		*f = (struct found){ .from = edge(t, 0, all, 0, key, 1 + my.ntyped, 0) };
		f->n = edge(t, f->from, all, 0, key, 1 + my.ntyped, 1) - f->from;
		f->at = f->from;
	}
}

/* Is word i of table t the first one in its name that begins like this? */
static int first_word(const uint8_t *p) { return (p[15] & 15) < (int)my.ntyped; }

/* Looks at some more of the words that were found: counts names, and notes which letters may come next. 0 = that was all */
static int count_on(void)
{
	int most = 256;
	for (int k = ARTIST; k <= TITLE; k++) {
		struct found *f = &my.found[k];
		for (; f->seen < f->n; f->seen++) {
			if (!most--)
				return 1;
			const uint8_t *p = at(IN_ARTISTS + k, f->from + f->seen);
			uint32_t c = my.ntyped < WORD ? p[1 + my.ntyped] : 0;
			if (c)
				my.can[c / 8] |= (uint8_t)(1 << c % 8);
			f->rows += (uint32_t)first_word(p);
		}
	}
	return 0;
}

/* The word in row i of what was found; its table is IN_ARTISTS + *kind. Names that have two such words stand there once. */
static uint32_t word_of(int i, int *kind)
{
	int k = ARTIST;
	uint32_t row = (uint32_t)i;
	for (; k < TITLE && row >= my.found[k].rows; k++)
		row -= my.found[k].rows;
	struct found *f = &my.found[k];
	*kind = k;
	if (f->rows == f->n)
		return f->from + row;
	if (row < f->row / 2) {
		f->row = 0;
		f->at = f->from;
	}
	/* `at` may stand on another word of a name before the one of that row */
	while (f->row < row || !first_word(at(IN_ARTISTS + k, f->at))) {
		f->row += (uint32_t)first_word(at(IN_ARTISTS + k, f->at));
		f->at++;
		if (f->at >= f->from + f->n)
			return f->from;
	}
	while (f->row > row) {
		f->at--;
		f->row -= (uint32_t)first_word(at(IN_ARTISTS + k, f->at));
	}
	return f->at;
}

/* ---------- rows ---------- */

/* The first song of the entry in row i (its note), or 0: it is one of our own. How many there are: my.many */
static uint32_t song_of(const struct view *v, int i, int *kind)
{
	int own = own_rows(v);
	*kind = v->kind;
	if (i < own)
		return 0;
	if (v->kind != FIND)
		return song_at(v->table, v->from + (uint32_t)(i - own));
	uint32_t word = word_of(i, kind), is = big4(at(IN_ARTISTS + *kind, word) + 12) >> 4;
	my.many = 1;
	return *kind == TITLE ? is : song_at((*kind == ARTIST ? BY_ARTIST : *kind == ALBUM ? BY_ALBUM : BY_GENRE) + 1, is);
}

static void read_row(int i)
{
	const struct view *v = my.v;
	struct row *r = row(i);
	int own = own_rows(v);
	if (r->at == i)
		return;
	*r = (struct row){ .at = i };
	if (i < own) {
		int n = v->kind == MAIN ? i + (i >= GENRE && my.chapters < 5) : i == 2 ? TITLE : ALL + i; /* Genres is there if there is a choice */
		r->is = -2 - n;
		r->icon = ours[n].icon;
		strcpy(r->label, tr(ours[n].label));
		r->count = n == TITLE ? v->kind == MAIN ? (int)ix.songs : v->songs : n <= GENRE ? (int)ix.t[ARTISTS + n].n : 0;
		return;
	}
	r->song = song_of(v, i, &r->kind);
	r->icon = v->kind == FIND || own == 3 ? ours[r->kind].icon : 0; /* where there are others, too */
	r->count = r->kind < TITLE ? my.many : 0;
	names_of(r->song);
	tell(r->label, r->kind, NAME - 1);
	strncpy(r->more, besides(r->kind), sizeof(r->more) - 1);
	if (r->kind == TITLE && v->fixed && names_in(v->by)[v->fixed - 1] == ALBUM)
		r->count = tag.number[0];
}

/* The rows around the highlighted one, which is `sel` from now on */
static void show(int sel)
{
	struct view *v = my.v;
	int top = v->top, last = my.total - !!my.total;
	if (sel > last)
		sel = last;
	top = first_row(top, sel, my.total);
	my.glide = top == v->top ? (sel - v->sel) * 15 : 0;
	v->sel = sel;
	v->top = top;
	for (int i = top; i < my.total && i < top + LINES; i++)
		read_row(i);
	v->on = sel >= 0 && my.total ? row(sel)->song : 0;
}

/* The page of the view that is asked for takes the place of the one on show */
PART(PAGE) static void turn(void)
{
	struct view *v = my.v;
	HERE(PAGE);
	my.seen = v;
	ui_scroll = my.glide = 0;
	for (int i = 0; i < LINES; i++)
		my.row[i].at = -1;
	int chapters = 4 + (ix.t[GENRES].n > 1);
	if (!my.chapters) { /* it has just been opened: the light stays where it was in the other one, which says so as if there were five rows */
		my.chapters = 5;
		v->kind = MAIN;
		v->sel = app_page & 7;
	}
	if (my.view->sel > 1) /* Genres came in between, or went: the light stays on its row */
		my.view->sel += chapters - my.chapters;
	my.chapters = (uint8_t)chapters;
	strcpy(my.title, tr(ours[v->kind].label));
	if (v->kind == FIND) {
		search();
		int n = 0;
		for (uint32_t i = 0; i < my.ntyped; i++) {
			n = put_utf8(my.title, n, NAME, far(my.typed[i]));
			strcpy(my.title + n, "_");
		}
	} else if (v->kind != MAIN) {
		range(v);
		if (v->old)
			find_again(v);
		if (v->fixed && names_of(v->of))
			tell(my.title, v->called, NAME - 1);
	}
	v->old = 0;
}

/* So many rows there are */
static int rows(void)
{
	const struct view *v = my.v;
	uint32_t n = 0;
	if (v->kind != FIND)
		return own_rows(v) + (v->kind == MAIN ? 0 : v->n);
	for (int k = ARTIST; k <= TITLE; k++)
		n += my.found[k].rows;
	return (int)n;
}

static void show_view(void)
{
	struct view *v = my.v;
	if (!part(PAGE))
		return;
	turn();
	my.counts = v->kind == FIND;
	while (my.counts && (clock_ms() - my.began < 250 || v->sel >= rows()))
		my.counts = (uint8_t)count_on();
	if (!may(my.cur))
		my.cur = nth(0);
	my.total = rows();
	show(v->sel);
	my.glide = 0;
	paint(0);
}

/* ---------- drawing ---------- */

/* ---------- keys ---------- */

static struct view *push(int kind, int by, int fixed, uint32_t of, int called)
{
	*++my.v = (struct view){ .kind = (uint8_t)kind, .by = (uint8_t)by, .fixed = (uint8_t)fixed, .of = of, .called = (uint8_t)called, .sel = -(kind == FIND) };
	return my.v;
}

static int both_sound(void) { return sound(&my.list_file) && sound(&my.note_file); }

/* The head of the tables is read from this file. 0 = they are not complete, or of another kind */
ALSO(PAGE) static int read_head(FIL *f)
{
	UINT n;
	if (f_read(f, &ix, sizeof(ix), &n) == FR_OK && n == sizeof(ix) && ix.sign == SIGN && ix.check == check(&ix.sign, sizeof(ix) - 4))
		return 1;
	memset(&ix, 0, sizeof(ix));
	return 0;
}

/* The notes go last: whatever else is still there is right as long as they are */
ALSO(PAGE) static void no_files(void)
{
	f_close(&my.list_file);
	f_close(&my.note_file);
	for (int i = 0; i < 3; i++) {
		f_unlink(lists_file(i));
		f_unlink(walk_file(i));
	}
	f_unlink(NOTES_FILE);
}

/* Opens the files. 0 = there are no tables */
PART(PAGE) static int open_files(void)
{
	HERE(PAGE);
	memset(&ix, 0, sizeof(ix));
	my.lists = (struct excerpt){ .file = &my.list_file, .in = (uint8_t *)strip, .room = 2048, .reads = 1 << 30 };
	my.notes = (struct excerpt){ .file = &my.note_file, .in = (uint8_t *)strip + 2048, .room = 2048, .reads = 1 << 30 };
	uint32_t newest = 0;
	for (int i = 0; i < 3; i++) {
		if (f_open(&my.list_file, lists_file(i), FA_READ) == FR_OK && read_head(&my.list_file) && ix.turn > newest) {
			newest = ix.turn;
			my.lists_in = (uint8_t)i;
		}
		f_close(&my.list_file);
	}
	if (!newest || f_open(&my.list_file, lists_file(my.lists_in), FA_READ) != FR_OK || !read_head(&my.list_file)
		|| f_open(&my.note_file, NOTES_FILE, FA_READ | FA_WRITE * !!can_write(CARD)) != FR_OK) {
		memset(&ix, 0, sizeof(ix));
		return 0;
	}
	my.lists.size = (uint32_t)f_size(&my.list_file);
	my.notes.size = (uint32_t)f_size(&my.note_file);
	int gone = my.lists.size / 8 < ix.t[IN_TITLES].at + 2 * ix.t[IN_TITLES].n || my.notes.size < ix.notes; /* somebody has deleted a part of it */
	if (gone || (ix.whole && ix.notes / 4 > ix.spent + OLD_NOTES && can_write(CARD))) { /* or nearly all of it is about songs that are gone */
		if (can_write(CARD)) /* everything from the start */
			no_files();
		memset(&ix, 0, sizeof(ix));
	}
	return ix.songs > 0;
}

/* What plays is a list in a file, or in memory (lists.h). This writes some more of it: a path to a line, and no more at a time than a slow
 * card takes while a song goes on. */
#define MOST_QUEUED 1000
#define COLLECTED ((char *)strip + 4096)
#define BLOCK 1024
_Static_assert(sizeof(strip) >= 4096 + BLOCK, "queue");
PART(PAGE) static void queue(void)
{
	UINT n = 0, done;
	HERE(PAGE);
	char *to = COLLECTED;
	uint32_t was = *play_list ? (uint32_t)f_tell(&my.queue) : 0;
	const struct view *v = &my.plays;
	my.began = clock_ms();
	memset(to, '\n', BLOCK);
	while (my.left && n < BLOCK - 512 && early()) {
		int kind;
		if (path_of(v->kind == FIND ? song_of(v, (int)my.next, &kind) : song_at(v->table, v->from + my.next % (uint32_t)v->n), to + n)) {
			char *s = strrchr(to + n, '/');
			*s = 0;
			waiting.song[(uint8_t)waiting.n++] = song_sum(s - (to + n) > 2 ? to + n : s == to + n ? "/" : "1:/", s + 1);
			*s = '/';
			n += strlen(to + n);
			to[n++] = '\n';
		}
		my.next += my.step;
		my.left--;
	}
	if (my.queue.obj.fs && (write_well(&my.queue, to, BLOCK, &done) != FR_OK || done < BLOCK)) { /* no room for more */
		f_lseek(&my.queue, was);
		f_truncate(&my.queue);
		f_sync(&my.queue);
		my.queue.obj.fs = 0;
		if (*play_list) { /* it plays already, and ends here */
			my.left = 0;
			return;
		}
		my.left = (int)least((uint32_t)my.left, MOST_WAITING - waiting.n); /* it is kept in memory */
	}
	if (!my.left || (int)waiting.n > 2 * np_total) { /* the player finds what was written before this; not each time, as it takes as long as the rest */
		f_sync(&my.queue);
		np_total = (int)waiting.n;
		app_counted_large();
	}
}

/* The rest of it, before the entries it is made of are gone; but nobody waits long for that: there are hours of music by then */
static void finish(void)
{
	for (int i = 20; my.left && part(PAGE); queue())
		if (!i--)
			my.left = 1;
}

/* Plays entry i of the page on show and goes on with those behind it, or with i = -1 all of its songs, shuffled. The first ones are
 * written now, the others while the music plays. */
PART(PAGE) static void play(int i)
{
	HERE(PAGE);
	const struct view *v = my.v;
	uint32_t all = (uint32_t)v->n, n = 0, step = 1;
	if (ask_tape()) /* first: until another song begins, the last one keeps its list and its order */
		return;
	my.plays = *v;
	if (i < 0) { /* from anywhere on, in larger steps if there are too many */
		all = (uint32_t)v->songs;
		if (!all)
			return;
		my.plays.kind = TITLE;
		my.plays.table = v->by;
		my.plays.from = v->first;
		my.plays.n = v->songs;
		i = (int)(clock_ms() % all);
		set.shuffle = 1;
	} else if (v->kind == FIND) { /* only songs are behind it */
		all = (uint32_t)(my.total - i);
	} else if (v->fixed && i < 100) { /* the list from its start: then the song has its number there */
		n = (uint32_t)i;
	}
	f_open(&my.queue, own_file(QUEUE), FA_WRITE | FA_CREATE_ALWAYS);
	uint32_t most = f_sync(&my.queue) == FR_OK ? MOST_QUEUED : MOST_WAITING;
	if (!both_sound())
		open_files();
	if (my.plays.table != v->table || v->sel < own_rows(v))
		step = set.shuffle ? (all - 1) / most + 1 : 1;
	my.step = step;
	my.next = (uint32_t)i - n;
	my.left = (int)least(all / step, most);
	np_total = 0;
	waiting.n = 0;
	*play_list = 0;
	do
		queue();
	while (my.left && waiting.n <= n);
	f_sync(&my.queue); /* the player reads it now */
	np_total = (int)waiting.n;
	play_from(my.queue.obj.fs ? own_file(QUEUE) : IN_MEMORY, (int)n);
	my.lists.have = my.notes.have = 0;
}

/* What the highlighted row leads to: an artist's albums, an album's songs. A list of only one would be a step without a choice. */
PART(PAGE) static int open_row(void)
{
	HERE(PAGE);
	struct view *v = my.v;
	const struct row *r = row(v->sel);
	int own = -2 - r->is, kind = r->kind;
	if (!my.total || own == -1)
		return 0;
	if (own == ALL && v->kind != TITLE) { /* its songs are shown behind the one that plays: whoever comes back finds them */
		push(TITLE, v->by, v->fixed, v->of, v->called);
		turn();
		my.total = rows();
		show(0);
		my.due = 0;
		if (!my.v->songs)
			return 0;
	}
	if (own == ALL) {
		set.shuffle = 0;
		play(0);
	} else if (own == MIXED) {
		play(-1);
	} else if (own < 0 && kind == TITLE) {
		play(v->sel - own_rows(v));
	} else if (own >= 0) { /* a chapter, or the songs of all that is on the page */
		int by = v->kind != MAIN ? v->by : own == ARTIST ? BY_ARTIST : own == ALBUM ? BY_ALBUM : own == GENRE ? BY_GENRE : TITLES;
		if (own == FIND)
			my.ntyped = 0;
		push(own, by, v->fixed, v->of, v->called);
		return 1;
	} else {
		struct view in = { .by = v->kind != FIND ? v->by : kind == ARTIST ? BY_ARTIST : kind == ALBUM ? BY_ALBUM : BY_GENRE, .fixed = v->fixed, .of = r->song };
		do
			in.kind = names_in(in.by)[++in.fixed];
		while (in.kind != TITLE && range(&in) && in.n == 1);
		push(in.kind, in.by, in.fixed, in.of, kind);
		return 1;
	}
	return 0;
}

static void go(int to)
{
	struct view *v = my.v;
	int last = my.total - !!my.total;
	if (to < 0)
		to = v->sel ? 0 : v->kind == FIND ? -1 : last;
	else if (to > last)
		to = v->sel < last ? last : 0;
	ui_scroll = 0;
	if (to < 0) { /* to the letters */
		v->sel = -1;
		my.glide = 0; /* or the light would have the rest of it where it is needed next: above the first row */
	} else {
		show(to);
	}
	paint(LIST_Y);
}

/* The row where another letter, kind or album begins */
ALSO(PAGE) static int jump(int d)
{
	const struct view *v = my.v;
	int own = own_rows(v), i = v->sel - (d < 0), n;
	HERE(PAGE);
	if (i < own) /* from our own rows to the first entry, or back */
		return d > 0 ? own : v->sel > 0 ? 0 : -1;
	if (v->kind == FIND) {
		n = 0;
		for (int k = ARTIST; k <= TITLE; n += (int)my.found[k++].rows)
			if (i < n + (int)my.found[k].rows)
				return d > 0 ? n + (int)my.found[k].rows : n;
		return my.total;
	}
	uint32_t e = v->from + (uint32_t)(i - own), end = v->from + (uint32_t)v->n;
	if (v->kind == TITLE && v->by != TITLES) { /* another album */
		int t = v->by + (v->by == BY_ARTIST ? 2 : v->by == BY_ALBUM ? 1 : 3);
		uint32_t a = edge4(t, 0, ix.t[t].n, 4, e, 1) - (d < 0);
		e = big4(at(t, a) + 4);
	} else {
		my.jumped = 1;
		int names = v->kind == TITLE ? TITLES : ARTISTS + v->kind, from = v->kind != TITLE;
		uint32_t is = v->kind == TITLE ? e : big4(at(v->table, e));
		uint8_t key[2] = { v->kind, at(names, is)[from] };
		if (d > 0 && key[1] == 255)
			return my.total;
		key[1] = (uint8_t)(key[1] + (d > 0));
		is = edge(names, 0, ix.t[names].n, 0, key + !from, 1 + (uint32_t)from, 0);
		e = v->kind == TITLE ? is : edge4(v->table, v->from, end, 0, is, 0);
	}
	if (e < v->from)
		e = v->from;
	return own + (int)((e < end ? e : end) - v->from);
}

/* Next and Previous: the row they lead to. my.jumped: it begins another letter */
PART(PAGE) static int leap(int d)
{
	HERE(PAGE);
	my.jumped = 0;
	int n = jump(d);
	if (both_sound())
		return n;
	my.jumped = 0; /* the card has failed, and it has lost its way: the light stays where it is */
	return my.v->sel;
}

/* That letter is shown large */
PART(PAGE) static void tell_letter(void)
{
	const struct view *v = my.v;
	uint8_t key[NAME_KEY];
	HERE(PAGE);
	if (v->sel < own_rows(v) || !names_of(row(v->sel)->song))
		return;
	name_key(key, name(v->kind));
	if (*key >= 0x22 && *key < 0xfb)
		app_jump(*key < '0' ? "0-9" : shown(*key));
}

static int press(int k)
{
	struct view *v = my.v;
	if (v->kind == MAIN)
		k = k == KEY_NEXT ? KEY_PLAY : k == KEY_PREV ? KEY_BACK : k;
	int d = k == KEY_MENU || k == KEY_PREV ? -1 : 1, i = v->sel, n;
	my.times = (k == KEY_MENU || k == KEY_DOWN) && clock_ms() - my.key_t < 110 ? my.times + 1 : 0; /* held: then it follows the last picture at once */
	if (i < 0 && (k != KEY_BACK || my.ntyped)) {
		n = part(PAGE) ? type(k) : -1;
		if (n > 0)
			show_view();
		else if (n)
			paint(LIST_Y);
		else
			show(0), paint(LIST_Y);
		return 1;
	}
	switch (k) {
	case KEY_BACK:
		if (v->kind == FIND && i >= 0) {
			v->sel = 0;
			go(-1);
			break;
		}
		if (v == my.view)
			return 0;
		my.v--;
		show_view();
		break;
	case KEY_PLAY:
		if (part(PAGE) && open_row())
			show_view();
		break;
	case KEY_MENU:
	case KEY_DOWN:
		go(i + d * (int)(1 + least(my.times / 8, 9)));
		break;
	default:
		if (part(PAGE))
			go(leap(d));
		if (my.jumped && part(PAGE))
			tell_letter();
	}
	return 1;
}

/* When key() and tick() are done */
static void done(void)
{
	if (!app_under) /* there it is not drawn */
		be_ready();
	app_works = my.left || my.revision != store_rev ? 2 : my.does > REST;
}

static int key(int k)
{
	int on = 1;
	my.began = clock_ms();
	if (k >= KEY_AGAIN) {
		part_in = 0;
		on = k == KEY_AGAIN || part(CONSTANTS); /* the cover of the song has been where they are */
	} else {
		my.lists.have = my.notes.have = 0;
		on = press(k);
	}
	done();
	return on;
}

/* ---------- what there is ---------- */

/* Beside the pages the program finds out what there is: it goes through all folders (bigwalk.h), and if that is not what the tables are about
 * it makes new ones (bigmake.h). Until these are there the old ones are in use. That is a matter of
 * minutes for hundreds of thousands of songs, once. */

/* That one takes over: with PAGE_FEW, or with PAGE_ALONE, as it does without the card, too */
static void small(uint8_t page)
{
	my.does = REST;
	app_page = page;
	app_next = NEXT_APPS(APP_LIBRARY, -1);
	app_busy = APP_OVER;
}

/* There may be other tables now, or none. All pages that are open find their places in them, or are left */
static int renew(void)
{
	if (!part(PAGE))
		return 0;
	int there = open_files();
	for (struct view *v = my.view; v <= my.v; v++)
		v->old = 1;
	while (my.v->fixed && !range(my.v))
		my.v--;
	show_view();
	return there;
}

/* Everything from the start: when it is opened, and whenever a card came or went. 0 = this is not the right program without it */
static int restart(void)
{
	int there = 0;
	my.left = 0;
	my.revision = store_rev;
	my.does = my.begun = my.tries = my.hurt = my.full = my.lost = 0;
	my.songs = my.furthest = 0;
	if (HAS(CARD))
		there = renew();
	if (can_write(CARD)) /* the notes are there: it was left in the middle, or the small one has too many names */
		my.does = WALKS;
	else if (!there)
		small(PAGE_ALONE);
	return my.does || there;
}

/* The small program takes over, and needs none of the files */
ALSO(PAGE) static void give_up(uint8_t page)
{
	no_files();
	small(page);
}

/* One of these is over. Returns 1 if there are other tables now. What fails is tried again some times: a card may do so for a moment. But if it was the song
 * that plays which could not be read, that does not count: it goes on behind such a place, and so does this */
PART(PAGE) static int then(int does)
{
	int makes = does > WALKS, over = makes ? my.made : my.walked, not_ours = my.unread != song.unread;
	HERE(PAGE);
	my.does = REST;
	my.unread = song.unread;
	if (!over) {
		if (not_ours || ++my.tries < 3) {
			my.does = WALKS;
		} else if (ix.songs <= (uint32_t)LARGE_FROM && !ix.whole) {
			give_up(PAGE_ALONE);
		} else { /* there is no room for others: those of before stay in use, without the new songs */
			my.full = 2 - both_sound();
			f_unlink(lists_file(my.lists_in + NEW));
			f_unlink(lists_file(my.lists_in + SPARE));
			my.due = least(my.due, LAST_Y);
		}
	} else if (makes) {
		if (over == TURNS) {
			my.does = does == MAKES ? JOINS : MAKES;
			return 0;
		}
		f_close(&my.list_file);
		my.lists_in = (uint8_t)((my.lists_in + (does == MAKES ? NEW : SPARE)) % 3);
		my.tries = my.anew = my.hurt = 0;
		return 1;
	} else if (over != SAME) {
		my.whole = over == OTHERS;
		my.does = MAKES;
		if (my.whole && ix.whole && my.songs <= (uint32_t)LARGE_FROM / 2 && ix.t[ARTISTS].n + ix.t[ALBUMS].n + ix.t[GENRES].n < 500) /* it is no large one any more */
			give_up(PAGE_FEW);
	}
	return 0;
}

/* The next piece of what is to be done; 0 = nothing */
static int work(void)
{
	if (!my.does && my.hurt && my.songs && !my.healed) {
		my.healed = my.anew = my.whole = 1;
		my.does = MAKES;
	}
	int does = my.does;
	if (!does)
		return 0;
	if (!part(does == JOINS ? JOIN : does == MAKES ? MAKE : my.begun ? TAGS : PAGE))
		return 1;
	if (!my.begun) {
		my.begun = 1;
		my.walked = my.made = FAILED;
		if (does == JOINS ? begin_join() : does == MAKES ? begin_make() : begin_walk())
			return 1;
	} else if (does == JOINS ? join_on() : does == MAKES ? make_on() : walk_on()) {
		return 1;
	}
#ifdef SIM
	if (getenv("STEPS_TOLD")) {
		static const char *const names[] = { "", "WALKS", "MAKES", "JOINS" };
		printf("%u ms: %s, walked %d, made %d, songs %u, folders %u, read %d, in the tables %u, tries %d\n", clock_ms(), names[does], my.walked, my.made,
			my.songs, my.folders, files_read, ix.songs, my.tries);
	}
#endif
	my.begun = 0;
	if (part(PAGE) && then(does) && renew() && !ix.whole)
		my.does = WALKS;
	return my.does;
}

static int open(void)
{
	if (!part(CONSTANTS))
		return 0;
	my.began = clock_ms();
	my.v = my.view;
	int there = restart();
	if (there) {
		if (app_page & 8) /* a list was on show in the other one, still without a row */
			press(KEY_PLAY);
		app_page = 0;
	}
	my.due = LCD_H; /* it is drawn now anyway */
	return app_next ? -1 : there;
}

static void tick(void)
{
	int more = 1;
	my.began = clock_ms();
	my.lists.have = my.notes.have = 0; /* something may have been drawn */
	if (my.revision != store_rev) {
		restart();
	} else if (!both_sound() && (my.lost > 3 ? my.began - my.lost_t > 1000 : ix.songs || my.lost)) { /* what goes on beside the pages does so from where that is noted */
		my.begun = 0;
		my.lost = renew() && both_sound() ? 0 : my.lost > 3 ? 4 : my.lost + 1;
		my.lost_t = my.began;
	}
	my.glide /= 2;
	if (my.due < LCD_H) {
		paint(my.due);
	} else if (my.runs && my.scrolled != ui_scroll) {
		my.scrolled = ui_scroll;
		draw(LAST_Y);
	} else if (my.left) {
		if (part(PAGE))
			queue();
	} else if (my.counts) {
		while (my.counts && early())
			my.counts = (uint8_t)count_on();
		my.total = rows();
		if (!my.counts)
			my.due = 0;
	} else if (my.began - my.lost_t > 1000) { /* a card that fails again and again must not hold up the pages */
		uint32_t is = my.does > WALKS ? my.percent : my.does != WALKS || !my.begun || w->songs < ix.songs ? my.songs : w->songs;
		if (FINDING && my.does && my.began - my.shown_t > 500) { /* until then it stays, whatever else is drawn */
			if (is > my.shown || my.shown & PERCENT)
				my.shown = is;
			my.shown_t = my.began;
			my.due = LAST_Y; /* before work(): that may ask for the whole page */
		}
		do
			more = work();
		while (more && early());
	}
	done();
	PROGRESS(more);
}

static void close(void)
{
#ifdef SIM
	void sim_library2(void);
	sim_library2();
#endif
	finish();
	f_close(&my.list_file);
	f_close(&my.note_file);
}

#ifdef SIM
#include <stdio.h>
#include <stdlib.h>

static uint32_t first_t, last_t, all_t; /* the first tables were there, the walk was over, all is done */
static int was_there;                   /* they were there when it was opened, and right */

/* LISTS=1 prints each list, as soon as it is complete: as the small program does (libapp.c) */
static void print_list(void)
{
	extern void sim_work(unsigned us); /* sim.c: the time goes on */
	static struct view at = { .kind = -1 };
	static uint32_t letters;
	struct view keep = *my.v, *v = my.v;
	if (!getenv("LISTS") || (at.kind == keep.kind && at.of == keep.of && at.by == keep.by && at.fixed == keep.fixed && letters == my.ntyped))
		return;
	at = keep;
	letters = my.ntyped;
	printf("LIST %s\nKIND %d\n", my.title, keep.kind);
	for (int i = 0; i < keep.fixed && names_of(keep.of); i++)
		printf("OF %d\t%s\n", names_in(keep.by)[i], name(names_in(keep.by)[i]));
	if (keep.sel < 0) {
		printf("LETTERS ");
		for (uint32_t c, k = 0; (c = nth((int)k)); k++)
			printf("%s", shown(c));
		printf("\nAT %s\n", shown(my.cur));
	}
	for (int i = 0; i < my.total; i++) {
		sim_work(100);
		my.began = clock_ms();
		show(i);
		struct row *r = row(i);
		int is = r->is ? -1 : r->kind;
		printf("ROW %d\t%s\t%d\t%s\n", is, r->label, r->count, is == ALBUM || is == TITLE ? r->more : "");
	}
	*v = keep;
	if (my.total)
		show(keep.sel < 0 ? 0 : keep.sel);
	*v = keep;
	my.glide = 0;
	my.due = 0;
}

static void progress(int more)
{
	extern int sim_waits; /* sim.c: until all is done, and shown; or 2, until the page is */
	if (my.due == LCD_H && !my.counts)
		sim_waits &= 1;
	more |= my.does || my.due < LCD_H || my.counts;
	if (!first_t && ix.songs) {
		first_t = clock_ms();
		was_there = !files_read;
	}
	if (my.does > WALKS)
		was_there = 0;
	if (!last_t && (my.does == MAKES ? my.whole : !my.does))
		last_t = clock_ms();
	if (!more && !all_t)
		all_t = clock_ms();
	if (!more)
		print_list();
	static int told, round;
	if (my.does > WALKS && (uint8_t)my.percent / 5 != told && getenv("STEPS_TOLD"))
		printf("%u ms: %d%%\n", clock_ms(), 5 * (told = (uint8_t)my.percent / 5));
	if (my.does == MAKES && my.begun && (int)m->at.round != round && getenv("STEPS_TOLD"))
		printf("%u ms: round %d\n", clock_ms(), round = (int)m->at.round);
	static uint32_t queue_t;
	if (my.left && !queue_t)
		queue_t = clock_ms();
	if (!my.left && queue_t) {
		printf("QUEUE: %u songs after %u ms\n", waiting.n, clock_ms() - queue_t);
		queue_t = 0;
	}
	sim_waits &= more | 2;
}

/* When it is left it tells what it has found, as the small program does. LIBDUMP=FILE: all of it */
void sim_library2(void)
{
	extern uint32_t sim_opened;
	printf("READING: the first song after %u ms, the last one after %u, in exact order after %u\n", first_t - sim_opened, last_t - sim_opened, all_t - sim_opened);
	printf("LIBRARY: %u songs, %u folders, %u artists, %u albums, %u genres, %u titles, on the card, %d read%s%s\n", ix.songs, ix.folders, ix.t[ARTISTS].n, ix.t[ALBUMS].n,
		ix.t[GENRES].n, ix.t[TITLES].n, files_read, was_there ? ", from the file" : "", my.does ? ", not complete" : "");
	if (!getenv("LIBDUMP") || !ix.songs)
		return;
	FILE *f = fopen(getenv("LIBDUMP"), "w");
	my.lists.have = my.notes.have = 0;
	for (int t = ARTIST; t <= TITLE; t++) {
		int table = t == ARTIST ? BY_ARTIST + 1 : t == ALBUM ? BY_ALBUM + 1 : t == GENRE ? BY_GENRE + 1 : TITLES;
		for (uint32_t i = 0; i + (t < TITLE) < ix.t[table].n; i++) {
			uint32_t ref = song_at(table, i);
			char path[512];
			if (!path_of(ref, path))
				continue;
			*strrchr(path, '/') = 0;
			fprintf(f, "%d\t%s\t%d\t%s\t%u\n", t, name(t), t == TITLE ? 1 : my.many, strrchr(path, '/') ? strrchr(path, '/') + 1 : path, ref);
		}
	}
	fclose(f);
}
#endif

APP_HEAD app_large = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 0 };
