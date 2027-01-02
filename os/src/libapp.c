/* Library: finds music by artist, album, genre and title, and by typing a few letters. See app.h. */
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
#include "nand.h"
#include "load.h"
#include "bits.h"
#include "lists.h"
#include "style.h"

/* The program is larger than its place in memory. Three parts of it take turns there, behind what is always needed: one that reads the tags
 * of a song (libtags.h), one for what happens only now and then: to begin, to play, and to write things down, and one for pages with more
 * than rows. They do not use each other: the linker makes sure. Nor may what they call bring in another one, as they have to be there when
 * it is done (tools/test_parts.py). */
enum { TAGS, RARE, PAGE };
static uint8_t part_in; /* the one that is there, + 1 */
#ifdef SIM
void sim_must(int ok, const char *what);
int sim_part(void);
#define PART(which) __attribute__((noinline))
#define ALSO(which)
#define WORDS(which)
#define OUTSIDE(what)
static int here(int which)
{
	sim_must(part_in == which + 1, "a part of the Library that is not there");
	return which;
}
static void still_here(int *which) { here(*which); }
#define HERE(which) __attribute__((cleanup(still_here))) int is_here = here(which) /* when it begins, and when it is done */
#else
#define PART(which) __attribute__((noinline, section(".libapp_" #which))) /* a function that others call, */
#define ALSO(which) __attribute__((section(".libapp_" #which)))           /* one for the part itself, */
#define WORDS(which) __attribute__((section(".libapp_" #which ".words"))) /* and what only the part reads */
/* What all parts need, and for which there is no room beside them: it lies with the system, for good */
#define OUTSIDE(what) __attribute__((noinline, section(".more." #what)))
#define HERE(which) (void)0
#endif

#include "libtags.h"

enum { FIND = BAND, MAIN, ALL, MIXED }; /* what a screen may show, besides ARTIST, ALBUM, GENRE and TITLE; and two rows that play */
#define LINES 5
#define LIST_Y (ROW_Y0 - GLOW) /* from here on a list is drawn: its light shines upwards, too */
#define KEY 8 /* letters of a name in the tables, at first (libindex.h) */

struct view {
	int kind;      /* of its entries */
	int of;        /* the entry it was opened from (is()): only what is like its song.. */
	uint32_t mask; /* ..in these bits of the run (libindex.h) is in here; 0 = everything */
	int sel, top;  /* in FIND sel is -1 while letters are chosen */
	int number;    /* the highlighted entry, by its number and.. */
	uint8_t pivot[KEY]; /* ..its letters, as the list may still grow; LIST is made around it. A row of our own has number -1 */
};

/* Nearly all variables: one behind the other they are reached with less code, and with the least those that come first. This order is the
 * best of some thousand that were tried. */
static struct {
	struct view *v;          /* the one that is asked for */
	const struct view *seen; /* the one on show, until the rows of the other are known */
	uint32_t ntyped, cur;    /* searching: how many letters, and the one that is highlighted */
	uint8_t chapters;        /* rows of the first screen: 4, or with Genres 5 */
	uint8_t works;           /* there is something left to do; 2 = as a storage or a song has changed, and with it what is on show */
	uint8_t deep;            /* so many pages, this one included, are to come back when all songs are known again: leave() */
	uint8_t above : 4;       /* so many rows were to be seen above the light */
	uint8_t alone : 2;       /* it is not to call the one for large collections: hand_over(); 2 = whatever happens */
	/* restart() clears what follows, up to view[] */
	int left, next;          /* what is to be played (lists.h): so many songs are still missing in `queue`; the next one: `source` */
	int due;                 /* from this line on something else is to be seen now */
	uint32_t shown_t;        /* the list on show was brought up to date; in the future: it has to be complete first */
	uint32_t collected;      /* libfile.h */
	uint16_t known;          /* the tables are from the file */
	uint16_t most;           /* so many songs are looked at: hand_over() */
	int over;                /* the walk through all folders is over: `now` */
	int matched, behind;     /* what scan() and holder() have found */
	uint32_t revision;
	int last;                /* found by scan() */
	int glide;               /* the highlight slides */
	int step;                /* from `next` to the one after it */
	int base;                /* the row where the entries in memory begin */
	int to;                  /* the row that is to be highlighted, once all is there that is on show then; -1 = the one that is, or `pivot` */
	int tried;               /* LIST has been made anew for it */
	int jumped;              /* it begins another letter: that is to be shown large */
	int slow;                /* so many turns that has taken: SLOW */
	int total;               /* rows */
	int pass;                /* if the list is made for this screen: the song that is looked at next */
	uint32_t here;           /* found by scan() */
	int list;                /* the table with the entries on show */
	int unsaved;             /* the tables are not in the file */
	int changed;             /* there is something new to show */
	int start;               /* all is to be played once the list is complete */
	int source;              /* `next` is an entry of this table, or, if this is -1, a song like `like` as far as `mask` says (struct view) */
	struct {
		int seen[2], reading;
		uint32_t sum;
	} now;                   /* how far the walk through all folders is */
	uint32_t began;          /* the last tick() */
	FIL queue;
	struct excerpt notes;
	uint32_t key_t;          /* the last picture */
	int scrolled;            /* the last line runs: so far */
	int first[2];            /* found by holder() */
	uint8_t fresh;           /* the file is new */
	uint8_t runs;            /* the last line is too long, and runs */
	uint8_t later;           /* a button that waits until it is to be seen where the last one has led */
	uint8_t there;           /* refresh() had time for everything */
	uint32_t last_album;
	int last_folder;
	int like;
	uint32_t mask;
	uint32_t times;          /* so often a key was repeated */
	FIL index;
	uint8_t can[32];         /* the letters that may come next, as in folded[] */
	struct view view[7];     /* what is on show, and what it was opened from */
	uint8_t typed[12];
	struct row {
		int is;              /* its song, and above bit 16 what of it. One of our own leads to: -2 - this. -1 = nothing */
		int count;
		const struct icon *icon;
		char label[NAME], more[NAME / 2];
	} row[LINES];            /* entry i is in row[i % LINES] */
	char title[NAME];        /* the last byte of these three is always 0 */
} my;

/* A part comes from the image, or the constants of the whole program, for which there is no room beside its code (link.ld) */
#define CONSTANTS ('W' - '0')
static __attribute__((noipa)) int part(int which)
{
	if (part_in == which + 1)
		return 1;
	part_in = 0;
	my.notes.have = 0;
	player_fill();
#ifdef SIM
	if (!sim_part())
		return 0;
	memset(strip, 0x55, 2048);
#else
	extern uint8_t libapp_part[], __libapp_part_most[], libapp_words[], __libapp_words_most[];
	static char name[] = "NOCLIBA0APP";
	name[7] = (char)('0' + which);
	int words = which == CONSTANTS;
	if (!load_by_strip(name, words ? libapp_words : libapp_part, (uint32_t)(words ? __libapp_words_most : __libapp_part_most)))
		return 0;
#endif
	player_fill();
	part_in = (uint8_t)(which + 1);
	return 1;
}

#ifdef SIM
static int files_read; /* for the lists: those without a note (libfile.h) */
static void progress(int more);
static void spoil(void *p, uint32_t n);
#define COUNT(n) files_read += (n)
#define PROGRESS(more) progress(more)
#define SPOIL(p, n) spoil(p, n)
#else
#define COUNT(n)
#define PROGRESS(more)
#define SPOIL(p, n)
#endif

static void finish(void);
#define NOBODY (1 << 23) /* no entry has this number */
#define WAIT (1 << 29) /* ms: as good as for ever */
#define EXACT 300      /* ms: so long all that is in sight may take to be in exact order; then it is shown as it is */
#define SLOW 10        /* turns of 30 ms: from then on it says that it is still at it */

/* Is there time to go on? Buttons are not kept waiting; nor is the player, which has to be back before the end of a song has been heard:
 * what is ready lasts for a tenth of a second at most. So in one tick(), with the key that follows, there is time to read or to draw. */
static int early(void) { return clock_ms() - my.began < 30; }

#include "libindex.h"
struct spot;
static int noted(struct spot *s, uint32_t mark);
static void note(void);
static void index_at(uint32_t at);
static const char unknown[] = "Unknown";
#include "libfind.h"
#include "libfile.h"

/* Is there more on the page than rows? What draws that has to be there whenever the page may be drawn, which others do as well: before
 * draw(), and when key() and tick() are done. */
static int special(void)
{
	const struct view *v = my.seen;
	return v->sel < 0 || (v->kind == MAIN ? my.chapters < LINES && (my.over | my.known) && !ix.full : my.total && my.total < LINES);
}

static void be_ready(void)
{
	if (special())
		part(PAGE);
}

OUTSIDE(draw) static void draw(int y)
{
	flush(); /* the same memory */
	be_ready();
	app_draw(y, LCD_H - y);
	my.notes.have = 0;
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

/* ---------- lists ---------- */

/* What decides about the place in LIST of the song in tag, or of entry p of table t: goes into folded[] */
static void list_key(int t, int p)
{
	int find = my.v->kind == FIND, n = find;
	uint32_t is = (uint32_t)p << 16;
	if (find) {
		*folded = (uint8_t)t;
	} else if (t < TITLE || my.v->mask) {
		if (t == TITLE) /* in an album by their numbers */
			is = part_of(my.here, ALBUM) << 16 | (tag.number[1] & 15u) << 12 | (tag.number[0] & 4095);
		is = __builtin_bswap32(is);
		n = 4;
		memcpy(folded, &is, 4);
	}
	name_key(folded + n, t == TITLE || find ? name(t) : "");
}

/* Puts song n into LIST, or entry p of table t, for which it stands */
static void offer(int t, int p, int n)
{
	list_key(t, p);
	put_in(LIST, n);
}

/* Is it the first one in the list on show that has this artist, album or genre? Only that one stands for them. */
static int leads(int t, int n) { return t == TITLE || alike(my.v->mask | bits(t), n, 0) == n; }

/* Does a word of folded[] begin with what was typed? Notes which letters come next. */
static int match(void)
{
	int found = 0, first = 1;
	for (const uint8_t *p = folded; *p; first = *p++ == ' ')
		if (first)
			for (uint32_t k = 0, i = 0;; k++) {
				uint32_t c = p[k];
				if (c - 1 < '0' - 1) /* a blank, or how long a number is */
					continue;
				if (i == my.ntyped) {
					if (c) /* or the name ends here, or what is known of it */
						my.can[c / 8] |= (uint8_t)(1 << c % 8);
					found = i;
					break;
				}
				if (c != my.typed[i++])
					break;
			}
	return found;
}

/* Looks at the next song for a list that needs all of the names; 0 = there is none */
static int pass_step(void)
{
	int t = my.v->kind, n = my.list == LIST && t < MAIN ? alike(my.v->mask, my.v->of, my.pass) : -1;
	if (n < 0)
		return 0;
	my.pass = n + 1;
	my.changed = 1;
	if (t < TITLE) { /* the run tells enough */
		int p = (int)part_of(my.here, t);
		my.pass = my.last + 1;
		if (leads(t, n))
			offer(t, p, n);
		return 1;
	}
	if (!song_names(n, 1))
		return 1;
	if (t == TITLE) {
		offer(TITLE, 0, n);
		return 1;
	}
	for (t = ARTIST; t <= TITLE; t++) {
		fold(name(t));
		if (match() && leads(t, n))
			offer(t, 0, n);
	}
	return 1;
}

/* All of the name of entry i in t, or what decides about its place in LIST */
static void whole(int t, int i)
{
	song_names(song_at(t, i), 0);
	if (t == LIST)
		list_key(my.v->kind == FIND ? *(place(LIST, i) + 2) : TITLE, 0);
	else
		fold(name(t));
}

/* Entries with the same letters are in the order in which they were found. This gives one of those like entry i its exact place: now all
 * of its name counts. 0 = all have theirs */
static int settle(int t, int i)
{
	uint8_t all[FOLDED], e[2 + KEY + 1];
	uint32_t size = ix.size[t];
	int lo = edge(t, place(t, i) + 2, 0), hi = edge(t, place(t, i) + 2, 1), many = hi - lo > entries(t) / 2 && (ix.out[t][0] | ix.out[t][1]);
	for (i = lo; i < hi && place(t, i)[1] & DONE >> 8;)
		i++;
	if (i == hi)
		return 0;
	place(t, i)[1] |= DONE >> 8;
	if (lo == i || many) /* not all of those may be in memory: they stay in the order of their folders */
		return 1;
	whole(t, i);
	memcpy(all, folded, FOLDED);
	for (hi = i; lo < hi;) { /* first the one before it: many are in order already */
		int mid = hi == i ? i - 1 : (lo + hi) / 2;
		whole(t, mid);
		if (memcmp(all, folded, FOLDED) < 0)
			hi = mid;
		else
			lo = mid + 1;
	}
	if (lo < i) {
		memcpy(e, place(t, i), size);
		move(t, i, -(int)size);
		memcpy(move(t, lo, (int)size), e, size);
		renumber(t, lo, i);
		my.changed = 1;
	}
	return 1;
}

/* ---------- what is on show ---------- */

/* Which entry of the table my.list is in row i; negative = one of our own rows, or one that is not in memory */
static int at(int i)
{
	i -= my.base;
	return i < entries(my.list) ? i : -1;
}

/* Entry i is highlighted, or will be: the list is made around it; negative = a row of our own is */
static void pin(int i)
{
	struct view *v = my.v;
	memset(v->pivot, 0, KEY);
	v->number = -1;
	if (i < 0)
		return;
	memcpy(v->pivot, place(my.list, i) + 2, letters_of(my.list));
	v->number = number_at(my.list, i);
}

/* What plays is a list in a file, or in memory (lists.h). This writes some more of it: a path to a line, and no more at a time than a slow
 * card takes while a song goes on. */
PART(RARE) static void queue(void)
{
	UINT n = 0, done;
	HERE(RARE);
	char *to = COLLECTED;
	uint32_t at = *play_list ? (uint32_t)f_tell(&my.queue) : 0;
	my.began = clock_ms();
	memset(to, '\n', 2 * BLOCK);
	show.here = 0; /* from now on scratch is the path of its folder */
	while (my.left && n < 2 * BLOCK - 512 && early()) {
		int song = my.source < 0 ? my.next = alike(my.mask, my.like, my.next) : song_at(my.source, my.next % entries(my.source));
		my.next += my.step;
		if (song < 0) /* on from the start */
			continue;
		if (locate(&show, song)) {
			path_join(to + n, scratch, fno.fname);
			n += strlen(to + n);
			to[n++] = '\n';
			waiting.song[(uint8_t)waiting.n++] = song_sum(scratch, fno.fname);
		}
		my.left--;
	}
	n = (n / BLOCK + 1) * BLOCK;
	if (my.queue.obj.fs && (write_well(&my.queue, to, n, &done) != FR_OK || done < n)) { /* no room for more */
		f_lseek(&my.queue, at);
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
		app_counted();
	}
}

PART(RARE) static void hurry(void)
{
	HERE(RARE);
	for (int i = 20; my.left; queue())
		if (!i--)
			my.left = 1;
}

/* The rest of it, before the entries it is made of are gone; but nobody waits long for that: there are hours of music by then */
static void finish(void)
{
	flush(); /* the same memory */
	if (my.left && part(RARE))
		hurry();
}

/* LIST is made anew, around my.v->pivot, of what belongs to the list on show, and that is shown when it is complete. But what Search
 * finds is shown at once, and then more of it. */
PART(RARE) static void begin(void)
{
	const struct view *v = my.v;
	HERE(RARE);
	ix.size[LIST] = 2 + KEY;
	ix.out[LIST][0] = ix.out[LIST][1] = 0;
	my.list = v->mask || v->kind > TITLE || (v->kind == TITLE && ix.out[TITLE][1] && mine(TITLE) > entries(TITLE) - 4 * LINES)
		? LIST : v->kind; /* TITLE has the beginning of all songs */
	my.pass = 0;
	my.shown_t = clock_ms() + (v->kind == FIND ? 0 : WAIT);
	show.note = NOTES;
	show.credit = ENOUGH;
}

static void collect(void)
{
	if (my.source == LIST) /* what plays is made of it */
		finish();
	move(my.list = LIST, 0, ix.at[LIST] - ix.at[LIST + 1]);
	if (part(RARE))
		begin();
}

/* Entries with the same number belong together: a letter, a kind, or an album. Next and Previous go from one to the next. */
static int group(int row)
{
	int i = at(row);
	if (i < 0)
		return -1;
	const uint8_t *p = place(my.list, i) + 2;
	if (my.v->mask) {
		int n = p[0] << 8 | p[1];
		if (my.v->kind == TITLE)
			return 256 + n;
		p = place(my.v->kind, n) + 2;
	}
	return *p;
}

/* Rows of our own before the entries */
static int own_rows(const struct view *v) { return v->kind == MAIN ? my.chapters : !ix.songs ? 0 : v->kind == TITLE ? 2 : v->mask ? 3 : 0; }

#define INSIDE(v) (v)->mask /* a part of the collection is on show: an artist, an album */
#define FINDING (!my.over && !my.known)
#define FULL ix.full
static inline const char *still(char *room) { return (void)room, "Still finding songs"; }
#include "libpage.h"

#define AT_MOST (uint16_t)(LARGE_FROM > MOST_SONGS ? MOST_SONGS : LARGE_FROM + 1) /* songs are looked at as long as the other program can take over */

/* The page of the view that is asked for takes the place of the one on show: with its title, and still without rows. The title may be a name
 * of the song that it was opened from: it has just been read. */
PART(PAGE) static void turn(void)
{
	const struct view *v = my.seen = my.v;
	HERE(PAGE);
	ui_scroll = my.glide = my.total = 0;
	for (int i = 0; i < LINES; i++)
		my.row[i] = (struct row){ .is = -1 };
	strcpy(my.title, tr(ours[v->kind].label));
	if (v->mask && *name(v->of >> 16))
		tell(my.title, v->of >> 16, NAME - 1);
	int n = 0;
	for (uint32_t i = 0; v->kind == FIND && i < my.ntyped; i++) {
		n = put_utf8(my.title, n, NAME, far(my.typed[i]));
		strcpy(my.title + n, "_");
	}
	if (v == my.view && !my.known && my.alone < 2) { /* nobody is in a list any more: now what is too much for this program can go to the other one */
		if (!my.alone)
			my.most = AT_MOST;
		if (ix.full || ix.songs >= my.most)
			my.over = 0; /* so that is found out once more: walked() */
	}
}

/* Genres is a chapter if there is a choice. What comes behind it moves then */
static void count_chapters(void)
{
	int had = my.chapters;
	my.chapters = 4 + (entries(GENRE) > 1);
	if (my.view->sel >= GENRE && had)
		my.view->sel += my.chapters - had;
}

/* A new list. What Search finds among the artists, albums and genres is there at once; the songs follow as they are passed */
static void begin_anew(void)
{
	my.to = -1;
	my.tried = 0;
	collect();
	memset(my.can, 0, sizeof(my.can));
	for (int f = ARTIST; my.v->kind == FIND && f <= TITLE; f++)
		for (int i = 0, of; i < entries(f); i++) {
			memset(folded, 0, FOLDED);
			memcpy(folded, place(f, i) + 2, letters_of(f));
			if (match() && f < TITLE && early() && song_names(of = song_at(f, i), 0))
				offer(f, 0, of);
		}
}

/* Goes on with the list until it may be shown: 0 = there is no time for that now */
static int is_collected(void)
{
	while ((int)(my.shown_t - clock_ms()) > 0) {
		if (!pass_step())
			my.shown_t = clock_ms();
		else if (!early())
			return 0;
	}
	return 1;
}

/* The chosen row, the first one in sight and how many there are, as the list is now; and how many of them are our own */
struct lies { int sel, top, total, own; };
static struct lies lies(const struct view *v)
{
	struct lies p = { .own = own_rows(v) };
	my.base = p.own + ix.out[my.list][0];
	p.total = my.base + entries(my.list) + ix.out[my.list][1];
	p.sel = my.to >= 0 ? my.to : v->number < 0 ? v->sel : my.base + mine(my.list);
	while (p.sel > 0 && p.sel >= p.total)
		p.sel--;
	p.top = first_row(my.jumped ? p.sel : my.works > 1 ? p.sel - my.above : my.to < 0 ? v->top + p.sel - v->sel : v->top, p.sel, p.total);
	return p;
}

/* Are the entries there that are in sight then, and in their exact order? 0 = now something has changed: to be asked once more; -1 = no time for that */
static int are_there(const struct view *v, struct lies p)
{
	int lacks = 0;
	for (int i = p.top - 1; i < p.total && i < p.top + LINES; i++) /* the one before it has to be there as well: a letter may begin with this one */
		if (at(i) < 0)
			lacks |= i >= p.own;
		else if (i >= p.top && v->kind != FIND && (int)(clock_ms() - my.shown_t) < EXACT && settle(my.list, at(i)))
			return early() ? 0 : -1;
	if (lacks > my.tried) {
		my.tried = 1;
		collect();
		return 0;
	}
	my.tried = lacks;
	return 1;
}

/* A row of our own: a chapter, or one in front of the entries */
static void own_row(struct row *r, const struct view *v, int i)
{
	int n = v->kind == MAIN ? i + (i >= GENRE && my.chapters < 5) : i == 2 ? TITLE : ALL + i;
	r->is = -2 - n;
	r->icon = ours[n].icon;
	strcpy(r->label, tr(ours[n].label));
	alike(v->mask, v->of, 0);
	r->count = n < TITLE ? entries(n) : n == TITLE ? my.matched : 0;
}

/* The row of entry e. 0 = there was no time to read its names: they come in the next turn. Until then it is no row, or a button would lead to what was in
 * its place */
static int entry_row(struct row *r, const struct view *v, int e, int own)
{
	int kind = v->kind == FIND ? *(place(LIST, e) + 2) : v->kind, what = (uint16_t)song_at(my.list, e) | kind << 16;
	r->icon = v->kind == FIND || own == 3 ? ours[kind].icon : 0; /* where there are others, too */
	if (r->is != what) {
		if (!early()) {
			*r = (struct row){ .is = -1 };
			return 0;
		}
		song_names(what, 0);
		tell(r->label, kind, NAME - 1);
		strncpy(r->more, besides(kind), sizeof(r->more) - 1);
		r->count = v->mask & bits(ALBUM) ? tag.number[0] : 0;
		r->is = what;
	}
	if (kind < TITLE) {
		alike(v->mask | bits(kind), what, 0);
		r->count = my.matched;
	}
	return 1;
}

static int make_row(const struct view *v, int i, int own)
{
	struct row *r = row(i);
	int e = at(i);
	if (e >= 0)
		return entry_row(r, v, e, own);
	r->is = -1;
	r->label[0] = 0;
	if (i < own)
		own_row(r, v, i);
	return 1;
}

/* Brings what is on show up to date, or begins it anew. What there is no time for is left to the next tick(), and the old rows stay until
 * then: 0. So all rows are where they belong when they are seen, unless that takes too long. */
static int refresh(int anew)
{
	struct view *v = my.v;
	struct lies p;
	int ready = 0, whole = 1;
	my.there = 0;
	count_chapters();
	if (anew)
		begin_anew();
	if (!may(my.cur))
		my.cur = nth(0);
	while (!ready) {
		if (!is_collected())
			return 0;
		ready = are_there(v, p = lies(v));
	}
	if (ready < 0 || (my.seen != v && !early()))
		return 0;
	if (my.seen != v) {
		if (v->mask)
			song_names(v->of, 0);
		if (!part(PAGE))
			return 0;
		turn();
	} else if (p.sel != v->sel) {
		my.glide = p.top == v->top ? (p.sel - v->sel) * 15 : 0;
	}
	my.total = p.total;
	v->sel = p.sel;
	v->top = p.top;
	if (my.works < 2 || my.to >= 0) /* else its place would be lost, as the list is still growing again */
		pin(at(p.sel));
	my.to = -1;
	for (int i = p.top; i < p.total && i < p.top + LINES; i++)
		whole &= make_row(v, i, p.own);
	int letter = group(p.sel);
	if (my.jumped && letter > 3 && letter < 0xfb)
		app_jump(letter < '0' ? "0-9" : shown((uint32_t)letter));
	my.jumped = 0;
	my.slow = whole ? 0 : SLOW;
	if (!whole) /* the page is not drawn before all rows are there */
		my.glide = 0;
	return my.there = whole;
}

/* Begins the view that is asked for. The page of the one before stays, with its light on a row, until all rows of this one are known. In
 * Search the letters are others at once. */
static void show_view(void)
{
	my.start = my.slow = 0;
	if (my.v->kind == FIND && part(PAGE))
		turn();
	refresh(1);
	paint(0);
}

/* ---------- keys ---------- */

static void push(int kind, uint32_t mask, int of)
{
	*++my.v = (struct view){ .kind = kind, .mask = mask, .of = of, .sel = -(kind == FIND), .number = -1 };
	if (kind == FIND)
		my.ntyped = 0;
	show_view();
}

/* Plays entry i of the list on show and goes on with those behind it, or with i = -1 all of its songs, shuffled. The first ones are
 * written now, the others while the music plays. */
#define MOST_QUEUED 1000 /* the file is read again for each song */
PART(RARE) static void play(int i)
{
	int all = entries(my.list), n = 0, from = my.list, step = 1, whole = my.start;
	HERE(RARE);
	my.start = 0;
	if (ask_tape()) /* first: until another song begins, the last one keeps its list and its order */
		return;
	if (whole)
		set.shuffle = 0;
	flush(); /* all of this needs the same memory */
	if (i < 0) { /* by their numbers from anywhere on, in larger steps if there are too many */
		my.mask = my.v->mask;
		my.like = my.v->of;
		from = -1;
		alike(my.mask, my.like, 0);
		all = my.matched;
		if (!all) /* there are no songs */
			return;
		i = (int)(clock_ms() % ((uint32_t)ix.songs | 1));
		set.shuffle = 1;
	} else if (my.v->kind == FIND) { /* only songs are behind it */
		all -= i;
	} else if (my.v->mask && i < 100) { /* the list from its start: then the song has its number there */
		n = i;
	}
	f_open(&my.queue, own_file(QUEUE), FA_WRITE | FA_CREATE_ALWAYS);
	int most = f_sync(&my.queue) == FR_OK ? MOST_QUEUED : MOST_WAITING;
	if (from < 0)
		step = (all - 1) / most + 1;
	my.source = from;
	my.step = step;
	my.next = i - n;
	my.left = least(all / step, most);
	np_total = 0;
	waiting.n = 0;
	*play_list = 0;
	do
		queue();
	while (my.left && (int)waiting.n <= n);
	f_sync(&my.queue); /* the player reads it now */
	np_total = (int)waiting.n;
	play_from(my.queue.obj.fs ? own_file(QUEUE) : IN_MEMORY, n);
	my.notes.have = 0;
}

/* What a page shows that is opened from this entry: an artist's albums, an album's songs. A list of only one would be a step without a
 * choice. */
PART(RARE) static int inside(int what, uint32_t *mask)
{
	int kind = what >> 16, n;
	HERE(RARE);
	do {
		*mask |= bits(kind);
		kind = kind == GENRE ? ARTIST : kind * 2 + 1;
		if (kind == TITLE)
			break;
		alike(*mask, what, 0);
		n = my.matched;
		alike(*mask | bits(kind), what, 0);
	} while (n == my.matched && (my.over | my.known));
	return kind;
}

static void open_row(void)
{
	const struct view *v = my.v;
	uint32_t mask = v->mask;
	int what = row(v->sel)->is, kind = what >> 16, own = -2 - what;
	if (own == -1) /* there is nothing */
		return;
	if (own == MIXED || kind == TITLE) {
		if (part(RARE))
			play(own < 0 ? at(v->sel) : -1);
	} else if (own >= 0) {
		int all = own == ALL;
		if (v->kind != TITLE)
			push(all ? TITLE : own, mask, v->of);
		my.start = all;
	} else if (part(RARE)) {
		kind = inside(what, &mask);
		push(kind, mask, what);
	}
}

/* Row n is to be highlighted, or with -1 what is at the pivot */
static void want(int n)
{
	my.to = n;
	my.tried = ui_scroll = my.slow = 0;
	my.shown_t = clock_ms();
	refresh(0);
	paint(LIST_Y);
}

static void go(int to)
{
	struct view *v = my.v;
	int last = my.total - !!my.total;
	if (to < 0)
		to = v->sel ? 0 : v->kind == FIND ? -1 : last;
	else if (to > last)
		to = v->sel < last ? last : 0;
	if (!to || to == last) /* the list may have to be made anew around it */
		memset(v->pivot, to ? 255 : 0, KEY);
	if (to < 0) { /* to the letters */
		v->sel = v->number = -1;
		my.glide = 0; /* or the light would have the rest of it where it is needed next: above the first row */
	}
	want(to);
}

/* Next and Previous: the row where another letter, kind or album begins. AT_PIVOT: it was put there, as it may not be in memory */
#define AT_PIVOT -2
PART(RARE) static int jump(int d)
{
	struct view *v = my.v;
	int i = v->sel - (d < 0), n = group(i);
	HERE(RARE);
	my.jumped = 1;
	if (n >= 0 && n < 255 && i < my.total - 1 && !v->mask) {
		memset(v->pivot, 0, KEY);
		v->pivot[0] = (uint8_t)(n + (d > 0));
		v->number = NOBODY;
		return AT_PIVOT;
	}
	while (n >= 0 && group(i) == n)
		i += d;
	pin(at(i - d));
	i += d < 0;
	return i != v->sel ? i : d < 0 ? -1 : own_rows(v);
}

static int press(int k)
{
	struct view *v = my.v;
	if (v->kind == MAIN)
		k = k == KEY_NEXT ? KEY_PLAY : k == KEY_PREV ? KEY_BACK : k;
	my.shown_t -= EXACT; /* no more waiting for the exact order: rows count as they are now */
	int there = refresh(0), d = k == KEY_MENU || k == KEY_PREV ? -1 : 1, i = v->sel, n;
	if (!there)
		my.due = least(my.due, LIST_Y);
	if (k != KEY_BACK && (!there || (my.due < LCD_H && !my.glide))) { /* first it is to be seen where the last button has led */
		my.later = (uint8_t)k;
		return 1;
	}
	my.later = my.deep = 0;
	my.notes.have = 0;
	my.times = (k == KEY_MENU || k == KEY_DOWN) && clock_ms() - my.key_t < 110 ? my.times + 1 : 0; /* held: then it follows the last picture at once */
	if (i < 0 && (k != KEY_BACK || my.ntyped)) {
		n = part(PAGE) ? type(k) : -1;
		if (n > 0)
			show_view();
		else
			want(n);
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
		open_row();
		break;
	case KEY_MENU:
	case KEY_DOWN:
		go(i + d * (int)(1 + least(my.times / 8, 9)));
		break;
	default:
		if (!part(RARE))
			break;
		n = jump(d);
		if (n == AT_PIVOT)
			want(-1);
		else
			go(n);
	}
	return 1;
}

/* When key() and tick() are done */
static void done(void)
{
	if (!app_under) /* there it is not drawn */
		be_ready();
	app_works = my.left || my.revision != store_rev ? 2 : my.works;
}

/* One that waits comes first, and if it still has to, this one is lost. But Back never waits, and what waited does not count any more. */
static int key(int k)
{
	int on = 1;
	if (k >= KEY_AGAIN) {
		part_in = 0;
		on = k == KEY_AGAIN || part(CONSTANTS); /* the cover of the song has been where they are */
	} else {
		if (my.later && k != KEY_BACK)
			press(my.later);
		if (!my.later || k == KEY_BACK)
			on = press(k);
	}
	done();
	return on;
}

/* ---------- */

/* An artist, an album or a genre has another place when the tables are made anew. It is found again by the sum of its name and a letter. */
static inline __attribute__((always_inline)) uint32_t trace(int t, int i)
{
	return i < entries(t) ? (uint32_t)number_at(t, i) | (uint32_t)place(t, i)[2] << 24 : 0;
}

/* So a page of one of them cannot stay, only the list from which it was opened. In a list of songs their numbers change, and the one that
 * was highlighted may be gone: if all storages are still there (`same`) its row counts. What has to be known for coming back is written
 * where it is not needed before. */
ALSO(RARE) static void leave(int same)
{
	struct view *v = my.v;
	uint32_t *names = (void *)&v->number; /* and pivot */
	if (my.deep)
		return;
	if (v->mask) {
		scan(0, 0, (uint16_t)v->of);
		for (int t = ARTIST; t <= GENRE; t++)
			names[t] = trace(t, (int)part_of(my.here, t));
	}
	for (my.deep = 1; v->mask; v--)
		my.deep++;
	my.v = v;
	my.above = (uint8_t)(v->sel - v->top);
	if (my.deep < 2)
		v[1].sel = same && v->kind >= TITLE ? v->sel : -1;
}

/* Now all songs are known. The page comes back as it was, if there still is something in it and no button was pressed meanwhile. 0 = the one
 * on show is the right one. */
ALSO(PAGE) static int come_back(void)
{
	struct view *v = my.v;
	const uint32_t *names;
	uint32_t want = 0;
	int n = -1;
	if (my.deep < 2) {
		if (my.deep && v[1].sel >= 0) {
			v->sel = v[1].sel;
			v->number = -1;
		}
		return 0;
	}
	v += my.deep - 1;
	names = (void *)&v->number;
	for (int t = ARTIST; t <= GENRE; t++) {
		int i = 0;
		while (i < entries(t) && trace(t, i) != names[t])
			i++;
		want |= (uint32_t)i << shift(t);
	}
	while (v > my.v && (n = scan(v->mask, want & v->mask, 0)) < 0)
		v--;
	for (struct view *all = v; all > my.v; all--) {
		all->of = (all->of & ~0xffff) | n;
		all->number = -1;
	}
	my.v = v;
	my.above = (uint8_t)(v->sel - v->top);
	my.total += !my.total; /* as if there were rows: a page that has none shows each one that comes, and the row would be lost */
	return n < 0 ? 0 : 2;
}

/* More songs than this program is good for, or more names than it has room for, belong to the one that has its tables on the card (bigapp.c). That
 * one has files there. The first time this one begins, so that a few songs are there at once, and when it meets too many the other takes over, on
 * the same row: walked(). */
static const char notes_file[] = NOTES_FILE;
PART(PAGE) static void hand_over(int full)
{
	HERE(PAGE);
	if (!my.over && !can_write(CARD)) /* it has no files there, and could make none */
		my.alone = 2;
	if (HAS(CARD)) /* if it has just refused a write it is started anew by this: what FatFs still wants to write there would be in the way of the walk */
		f_opendir(&walk.in, "/");
	if (my.alone < 2 && (full | my.over | ix.full || (!my.alone && ix.songs > LARGE_FROM))) {
		int i = my.view->sel;
		app_page = (uint8_t)(i + (i > 1 && my.chapters < 5) + (my.v > my.view ? 8 : 0)); /* which of the five it is, and whether its list is on show */
		app_next = NEXT_APPS(APP_LARGE, -1);
		app_busy = APP_OVER;
	}
	my.most = my.known && ix.full ? (uint16_t)ix.songs : my.alone ? MOST_SONGS : AT_MOST;
	my.revision = store_rev;
}

/* Returns what hand_over() has to know: if all is found out anew, whether there were too many songs or names */
PART(RARE) static int forget(int anew)
{
	int had = anew && ix.full;
	HERE(RARE);
	if (!my.v) { /* it has just been opened */
		my.v = my.view;
		my.v->kind = MAIN;
		my.v->number = -1;
		my.works = 1;
	} else if (my.revision != store_rev) {
		my.works = 2;
	}
	leave(my.works > 1 && ix.stores == stores);
	f_close(&my.index);
	my.alone = !HAS(CARD) || app_page == PAGE_ALONE ? 2 : app_page == PAGE_FEW ? 1 : my.revision == store_rev ? my.alone : 0;
	app_page = 0;
	memset(&my.left, 0, (size_t)((char *)my.view - (char *)&my.left));
	my.over = !my.alone && f_open(&file, notes_file, FA_READ) == FR_OK; /* the other one has files: nothing is to be done here, and ours are not looked for */
	if (!my.over && restore() && !anew) {
		my.known = 1;
	} else {
		memset(&ix, 0, sizeof(ix));
		ix.stores = stores;
		ix.wide = 1;
		for (int t = 0; t <= TABLES; t++)
			ix.size[t] = t < TITLE ? 2 + KEY + 1 : t <= LIST ? 2 + KEY : t < FOLDERS ? 2 : 1;
	}
	my.now.seen[FOLDER] = STORES;
	my.most = MOST_SONGS;
	walk.here = show.here = 0;
	return had;
}

/* Everything from the start; with `anew` without regard to the tables in the file. A list of artists, albums, genres or songs stays
 * on show, or what is searched for; what it was opened from may be gone. */
static int restart(int anew)
{
	finish(); /* what was chosen before a card came or went */
	if (!part(RARE))
		return 0;
	int had = forget(anew);
	if (!part(PAGE))
		return 0;
	hand_over(had);
	turn();
	show_view();
	return 1;
}

static int open(void)
{
	if (!part(CONSTANTS))
		return 0;
	int there = restart(0);
	my.due = LCD_H; /* it is drawn now anyway */
	return app_next ? -1 : there; /* the program for large collections is the right one */
}

/* The walk through all folders is over. 1 = the tables from the file are of other songs, or this is a matter for the other program; 2 = another page
 * is on show now; 3 = there are no songs */
PART(PAGE) static int walked(void)
{
	HERE(PAGE);
	if (my.now.seen[SONG] >= my.most && !my.alone)
		ix.full = 1;
	if (ix.full && my.alone < 2) {
		if (my.v == my.view || !ix.songs) {
			if (!my.alone) /* an empty file is the sign for the next time; if there is no room for it this program does what it can */
				my.alone = f_open(&file, notes_file, FA_WRITE | FA_OPEN_ALWAYS) == FR_OK && f_close(&file) == FR_OK ? 1 : 2;
			my.revision = store_rev; /* if the card refused that it was started anew: forget() */
			return 1;
		}
		if (my.most < MOST_SONGS) { /* the other one has nothing to show for a while. So as long as somebody is in a list, that goes on growing: turn() */
			my.most = MOST_SONGS;
			return ix.full = 0;
		}
	}
	my.over = my.changed = 1;
	if (!my.known) {
		my.unsaved = ix.songs > 0;
	} else if (my.now.sum != ix.sum) {
		return 1;
	}
	if (!ix.songs) { /* what to do then is said there */
		app_next = NEXT_MUSIC;
		app_busy = APP_OVER;
		return 3;
	}
	int n = come_back();
	my.deep = 0;
	return n;
}

/* The next piece of what is to be done; 0 = nothing */
static int work(void)
{
	if (pass_step())
		return 1;
	if (my.start && entries(my.list) && part(RARE)) {
		play(0);
		return 1;
	}
	if (my.over) {
		for (int t = LIST; t >= ARTIST; t--)
			for (int i = 0; i < entries(t); i++)
				if (!(place(t, i)[1] & DONE >> 8) && settle(t, i))
					return 1;
		return 0;
	}
	int n = step();
	if (n >= 0 && !my.known) {
		learn(&walk, 0, 1);
		add(n);
		my.changed = 1;
	}
	if (n != -1)
		return 1;
	n = part(PAGE) ? walked() : 0;
	if (n == 1)
		return restart(1);
	if (n == 2)
		show_view();
	return n < 3;
}

static void tick(void)
{
	int more = 1;
	my.began = clock_ms();
	if (my.revision != store_rev)
		restart(0);
	my.notes.have = 0; /* something may have been drawn */
	if (my.due < LCD_H && (++my.slow == SLOW || (my.glide && !my.there))) {
		/* The rows that come are not known yet. Meanwhile the light rests on the old one, and after a while the page says so. */
		my.glide = 0;
		draw(my.due);
		return;
	}
	my.glide /= 2;
	if (my.later)
		press(my.later);
	if (my.due < LCD_H) {
		if (++my.slow == SLOW) /* then the new page comes with what is known of it, and says so */
			draw(my.due);
		else if (refresh(0))
			paint(my.due);
	} else if (my.runs && my.scrolled != ui_scroll) {
		my.scrolled = ui_scroll;
		draw(LAST_Y);
	} else if (my.left) {
		if ((!sounding() || !nand_due()) && part(RARE))
			queue();
	} else {
		do
			more = work();
		while (more && !my.left && early());
		flush();
		if (!more && my.unsaved && may_write() && part(RARE))
			save();
		if (!more && !my.changed)
			my.works = (uint8_t)my.unsaved;
		if (my.changed && (!my.total || (int)(my.began - my.shown_t) > 400)) {
			my.changed = 0;
			my.due = LIST_Y;
			my.shown_t = my.began;
		}
	}
	done();
	PROGRESS(more || (my.unsaved && may_write()) || my.left);
}

static void close(void)
{
#ifdef SIM
	void sim_library(void);
	sim_library();
#endif
	finish();
	f_close(&my.index);
}

#ifdef SIM
#include <stdio.h>
#include <stdlib.h>

static int spoilt;
/* LIBSPOIL=N: one in N times, what comes from the file is not what was written although its sum is right: as if somebody meant harm */
static void spoil(void *p, uint32_t n)
{
	if (!getenv("LIBSPOIL") || rand() % atoi(getenv("LIBSPOIL")))
		return;
	spoilt++;
	for (int i = 1 + rand() % 4; i; i--) {
		uint32_t o = (uint32_t)rand() % (rand() % 2 ? n : 64);
		((uint8_t *)p)[o] = rand() % 2 ? (uint8_t)rand() : (uint8_t)-(rand() % 2);
	}
}

static uint32_t first_t, last_t, all_t;

/* LISTS=1 prints each list, as soon as it is complete */
static void print_list(void)
{
	extern void sim_work(unsigned us); /* sim.c: the time goes on */
	static struct view at = { .kind = -1 };
	static uint32_t letters;
	struct view keep = *my.v;
	if (!getenv("LISTS") || (at.kind == keep.kind && at.of == keep.of && at.mask == keep.mask && letters == my.ntyped))
		return;
	at = keep;
	letters = my.ntyped;
	printf("LIST %s\n", my.title);
	printf("KIND %d\n", keep.kind);
	for (int t = ARTIST; t < TITLE; t++)
		if (keep.mask & bits(t) && song_names(keep.of, 0))
			printf("OF %d\t%s\n", t, name(t));
	if (keep.sel < 0) {
		printf("LETTERS ");
		for (uint32_t c, k = 0; (c = nth((int)k)); k++)
			printf("%s", shown(c));
		printf("\nAT %s\n", shown(my.cur));
	}
	for (int i = 0; i < my.total; i++) {
		struct row *r = row(i);
		r->is = -1;
		my.to = i;
		my.tried = 0;
		do {
			sim_work(100);
			my.began = clock_ms();
			if ((int)(my.began - my.shown_t) > 0) /* it may take as long as it likes */
				my.shown_t = my.began;
		} while (!refresh(0) || r->is == -1);
		printf("ROW %d\t%s\t%d\t%s\n", r->is >> 16, r->label, r->count, r->is >> 16 == ALBUM || r->is >> 16 == TITLE ? r->more : "");
	}
	*my.v = keep;
	my.tried = 0;
	my.due = 0;
}

static void progress(int more)
{
	extern int sim_waits; /* sim.c: until all is done, and shown; or 2, until the page is */
	if (my.due == LCD_H && !my.later)
		sim_waits &= 1;
	more |= my.changed || my.due < LCD_H;
	if (!first_t && (ix.songs || !more))
		first_t = clock_ms();
	if (my.over && !last_t)
		last_t = clock_ms();
	if (!more && !all_t)
		all_t = clock_ms();
	if (!more)
		print_list();
	static uint32_t queue_t;
	if (my.left && !queue_t)
		queue_t = clock_ms();
	if (!my.left && queue_t) {
		printf("QUEUE: %u songs after %u ms\n", waiting.n, clock_ms() - queue_t);
		queue_t = 0;
	}
	sim_waits &= more | 2;
}

void sim_library(void)
{
	extern uint32_t sim_opened;
	printf("READING: the first song after %u ms, the last one after %u, in exact order after %u\n", first_t - sim_opened, last_t - sim_opened, all_t - sim_opened);
	printf("LIBRARY: %d songs, %d folders, %d artists, %d albums, %d genres, %d titles, %u runs, %d bytes, key %d, %d read%s%s\n", ix.songs, my.now.seen[FOLDER], entries(ARTIST), entries(ALBUM), entries(GENRE), entries(TITLE), ix.runs, ix.at[TABLES] + 4 * ix.runs, ix.size[TITLE] - 2, files_read, my.known ? ", from the file" : "", my.over ? "" : ", not complete");
	if (spoilt)
		printf("SPOILT: %d\n", spoilt);
	if (!getenv("LIBDUMP"))
		return;
	FILE *f = fopen(getenv("LIBDUMP"), "w");
	for (int t = ARTIST; t <= TITLE; t++)
		for (int i = 0; i < entries(t); i++) {
			int n = song_at(t, i), all = my.matched;
			if (song_names(n, 0))
				fprintf(f, "%d\t%s\t%d\t%s\t%d\n", t, name(t), t == TITLE ? 1 : all, show.name, n);
		}
	fclose(f);
}
#endif

APP_HEAD app_library = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 0 };
