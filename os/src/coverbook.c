/* What a short list of books tells of the chosen one, below their sign (main.c): who has written it, and the page on which it was left, of how
 * many; or that it is new. This takes turns with the parts that make covers (coverart.h) and works like them, a little at a time: no button
 * waits for it, and no song. It looks at all entries of the list, one after the other, and then once through the file of places: so whichever
 * is chosen next, it can be told at once. */
#include "covertask.h"
#include "books.h"
#include "codec.h"
#include "fs.h"
#include "ui.h"
#include "app.h"

#define SHELF 4 /* books at most */
#define SOON 6  /* of ui_scroll, a quarter of a second: who only passes through does not want to know */
#define TOP 114 /* here it begins */
#define WHO_Y 116
#define PAGE_Y 132
#define ONLY_Y 126 /* if no author is known */
#define LINE_Y 151
#define LINE_W 106
#define NAME_MOST 64 /* letters */
#define WHO_MOST 128 /* bytes */
#define PARAGRAPH 48 /* bytes; no heading has a line as long as that */

/* what is looked for: an entry; what is in it, if it is a folder; the file of places, in the player and on the card; the records in it */
enum { ENTRY, WITHIN, OURS, CARDS, RECORD, KNOWN };
static struct {
	uint32_t list;          /* this is about the folder that was read then */
	int chosen, at;         /* the entry that is chosen, and the one that is looked at */
	int moved;              /* ui_scroll when a long name was drawn last */
	uint8_t stage, inside;  /* inside: goes through `dir` */
	uint8_t y;              /* what is on the display from here on is not right yet */
	uint8_t runs;           /* the name has no room, and moves */
	uint8_t failed;         /* the file of places could not be read to its end: nobody knows whether a book is new */
	uint8_t letters;        /* the size that was chosen last, in whatever book */
	uint32_t last;          /* the newest record of all */
	uint32_t books, others; /* in a folder */
	DIR dir;
	FIL file;
	struct entry {
		uint32_t name, folder, size;
		uint32_t turn, place, page, pages, percent; /* of its newest record; turn 0: it is new */
		uint8_t like;
		char who[WHO_MOST], line[24];
	} entry[SHELF];
} my;
static uint8_t buf[4096] __attribute__((aligned(4)));

/* ---------- who has written it ---------- */

#define HEAD sizeof(buf) /* the author is looked for in so many bytes at the beginning of a book, */
#define LINES 64 /* and lines */
static struct { uint8_t code, unit; uint32_t t0, t1; } b;
static int at(uint32_t o) { return o < b.t1 ? buf[o] : -1; }
#define LOADED
#define LOADED_CONST
#include "booktext.h"

/* The next line with something in it, or its beginning. Returns how many bytes that is, 0: there is none */
static int get_line(uint32_t *o, char *s, int most)
{
	int n = 0, gap = 0;
	for (uint32_t c; (c = next(o)) && (c != '\n' || !n); )
		if (c == ' ' || c == 0xa0 || c == '\n') {
			gap = n;
		} else if (c != NOTHING) {
			n = put_utf8(s, gap ? put_utf8(s, n, most, ' ') : n, most, c);
			gap = 0;
		}
	s[n] = 0;
	return n;
}

/* What stands before a name, or alone in the line above it; what stands there with a colon; and what no name begins with */
static const char by[] = "BY\0VON\0PAR\0POR\0DI\0DOOR\0AF\0AV\0PRZEZ\0";
static const char author[] = "AUTHOR\0AUTOR\0AUTEUR\0AUTORE\0\u0410\u0412\u0422\u041e\u0420\0\u4f5c\u8005\0";
static const char other[] = "THE\0A\0AN\0DER\0DIE\0DAS\0EIN\0EINE\0LE\0LES\0UN\0UNE\0UNA\0LOS\0TABLE\0ALL\0";

/* If s begins with one of these words, and there is a colon behind it (or if it does without one, a space or nothing): what follows */
static const char *after(const char *list, const char *s, int colon)
{
	for (; *list; list = strchr(list, 0) + 1) {
		const char *p = s, *q = list, *rest;
		uint32_t c, w;
		do {
			rest = p;
			c = g_next(&p);
			w = g_next(&q);
		} while (w && g_plain(c) == w);
		if (w || (c != ':' && c != 0xff1a && (colon || (c && c != ' '))))
			continue;
		while ((c = g_next(&rest)) == ' ' || c == ':' || c == 0xff1a)
			p = rest;
		return p;
	}
	return 0;
}

static uint32_t lower(uint32_t c)
{
	static const uint8_t far[] = { 32, 80, 1 };
	for (int i = 0; i < 3; i++)
		if (ff_wtoupper(c + far[i]) == c)
			return c + far[i];
	return c;
}

/* Is it a name? If the text does not say so (sure): two to five words with capital letters, and between them small ones as "von".
 * What is in brackets, as the years of a life, is left out, and what has a colon is something else. LEWIS CARROLL gets small letters, but not
 * the II of a king. */
static int take_name(char *to, const char *s, int sure)
{
	uint32_t c[NAME_MOST], one;
	int n = 0, words = 0, calm = 0, k = 0, last = 0, within = 0;
	while (n < NAME_MOST && (one = g_next(&s)) && (sure || one != '/')) {
		if (one == ':' || one == 0xff1a)
			return 0;
		within |= one == '(';
		if (!within && (one != ' ' || (n && c[n - 1] != ' ')))
			c[n++] = one;
		within &= one != ')';
	}
	while (n && (c[n - 1] == ' ' || c[n - 1] == ',' || c[n - 1] == ';'))
		n--;
	if (n < 2 || (n == NAME_MOST && !sure))
		return 0;
	for (int i = 0; i < n; i++) {
		int small = ff_wtoupper(c[i]) != c[i];
		calm |= small;
		if (!sure && c[i] - '0' < 10)
			return 0;
		if (i && c[i - 1] != ' ')
			continue;
		words++;
		last = i;
		int end = i + 1;
		while (end < n && c[end] != ' ')
			end++;
		if (!sure && (small ? end - i > 3 || !i || end == n : lower(c[i]) == c[i]))
			return 0;
	}
	if (!sure && words - 2u > 3)
		return 0;
	int number = last;
	while (number < n && (c[number] == 'I' || c[number] == 'V' || c[number] == 'X'))
		number++;
	for (int i = 0; i < n; i++)
		k = put_utf8(to, k, WHO_MOST, calm || !i || lower(c[i - 1]) == c[i - 1] || (i > last && number == n) ? c[i] : lower(c[i]));
	to[k] = 0;
	return 1;
}

/* "Chapter 1", "III. The Storm", "12", "# The Storm". 1984 may be a title. */
static int heading(const char *s)
{
	char head[4];
	const char *p = s;
	while ((unsigned)(*p - '0') < 10)
		p++;
	if (p > s)
		return p < s + 4 && (!*p || *p == '.');
	while (*p == 'I' || *p == 'V' || *p == 'X')
		p++;
	if (*s == '#' || (p > s && (!*p || *p == '.' || *p == ' ')))
		return 1;
	for (int i = 0; i < 4; i++)
		head[i] = (char)g_plain(g_next(&s));
	for (p = words; *p; p += 4)
		if (!memcmp(p, head, 4))
			return 1;
	return 0;
}

/* The author stands below the title as tools/book.py writes it, or behind "Author:" or "by"; or the line below the title looks like a name, and
 * then the text begins soon. */
static void find_author(char *who, uint32_t bytes)
{
	char s[NAME_MOST * 2], below[WHO_MOST];
	int title = 0, sure, len;
	b.t1 = bytes;
	if (!text_code(text_begins(), 0, 1))
		return;
	uint32_t o = b.t0;
	for (int i = 0; i < LINES && (len = get_line(&o, s, sizeof(s))); i++) {
		wdt_feed(); /* all of them take longer than a song can wait */
		if (i == 1 && !memcmp(s, "#### ", 5) && take_name(who, s + 5, 1))
			return;
		const char *rest = after(author, s, 1);
		sure = !!rest;
		if (!sure && i && i < 12)
			rest = after(by, s, 0);
		if (rest) {
			if (!*rest && get_line(&o, s, sizeof(s)))
				rest = s;
			if (take_name(who, rest, sure))
				return;
		}
		int begins = heading(s);
		if (!i) {
			title = len < NAME_MOST && !begins;
		} else if (i == 1) {
			title = title && !begins && !after(other, s, 0) && take_name(below, s, 0);
		} else if (title && (begins || len >= PARAGRAPH)) {
			strcpy(who, below); /* unless something better comes */
			title = 0;
		} else if (i > 3) {
			title = 0;
		}
	}
}

/* ---------- the file of places ---------- */

/* Looks for a file or a folder, so many entries at a time. 1 = there it is; -1 = it is not */
static int seek(const char *folder, const char *name)
{
	if (!my.inside && (!folder || f_opendir(&my.dir, folder) != FR_OK))
		return -1;
	my.inside = 1;
	for (int i = 0; i < 16; i++) {
		int more = f_readdir(&my.dir, &fno) == FR_OK && fno.fname[0];
		if (more && !same_name(fno.fname, name))
			continue;
		my.inside = 0;
		return more && f_found(&my.dir, &my.file) ? 1 : -1;
	}
	return 0;
}

/* Counts what is in a folder, so many entries at a time. 1 = that was all */
static int count(void)
{
	for (int i = 0; i < 16; i++) {
		if (f_readdir(&my.dir, &fno) != FR_OK || !fno.fname[0])
			return 1;
		if (belongs(&my.dir, BOOKS))
			++*(fno.fattrib & AM_DIR ? &my.others : &my.books);
	}
	return 0;
}

/* This is a record of one of the books: is it the newest? Returns that book */
static struct entry *newer(const struct head *h, uint32_t turn)
{
	if (turn > my.last) {
		my.last = turn;
		my.letters = h->like[0];
	}
	for (struct entry *e = my.entry; e < my.entry + nent; e++)
		if (turn > e->turn && h->name == e->name && (h->dir == e->folder || h->size == e->size)) {
			e->turn = turn;
			e->like = h->like[0];
			e->place = h->place;
			e->page = e->pages = 0;
			e->percent = (uint32_t)((float)h->place * 100 / (float)h->size + .5f);
			return e;
		}
	return 0;
}

/* Eight records more. 1 = there are no others */
static int records(void)
{
	const struct book_record *r = (const void *)buf;
	struct entry *e;
	uint32_t pair = 0;
	UINT n;
	my.failed = f_read(&my.file, buf, sizeof(buf), &n) != FR_OK || n < sizeof(buf);
	if (my.failed)
		return 1;
	for (int i = 0; i < 8; i++, r++) {
		uint32_t turn = r->sum == record_sum(r) ? r->h.turn : 0;
		pair = turn | (i & 1 ? pair : 0);
		if ((i & 1) && !pair)
			return 1;
		if ((e = newer(&r->h, turn))) {
			e->pages = r->pages / TYPES;
			e->page = r->h.size == e->size && r->pages % TYPES == e->like ? r->page : 0;
			e->percent = r->percent ? r->percent : e->percent;
		}
	}
	return f_tell(&my.file) >= RECORDS * 512;
}

static void put_number(char *to, uint32_t n, const char *word)
{
	num_str(to, n);
	strcpy(strchr(to, 0), word);
}

/* With other letters, or if the file has been changed, it has other pages. */
static void tell(struct entry *e)
{
	if (e->page && e->like == my.letters) {
		strcpy(e->line, "Page ");
		put_number(e->line + 5, e->page, e->page <= e->pages ? " of " : "");
		if (e->page <= e->pages)
			num_str(strchr(e->line, 0), e->pages);
	} else if (e->place) {
		put_number(e->line, e->percent ? e->percent : 1, "% read");
	} else {
		strcpy(e->line, my.failed ? "" : "New");
		e->turn = 0;
	}
}

/* Everything has been looked for. What could not be written is only in memory. */
static void all_known(void)
{
	for (int i = 0; i < KEPT; i++)
		newer(&books_kept.book[i].h, books_kept.book[i].h.turn);
	for (int i = 0; i < nent; i++)
		if (ent_kind(i) == K_SONG)
			tell(&my.entry[i]);
	my.stage = KNOWN;
	my.y = TOP;
}

/* A little of the way through the entries of the list */
static int look(struct entry *e)
{
	UINT n;
	int r, folder = ent_kind(my.at) == K_DIR;
	if (my.stage == WITHIN) {
		if (!count())
			return 0;
		n = my.books ? my.books : my.others;
		put_number(e->line, n, my.books ? " books" : " folders");
		if (n < 2)
			e->line[n * (strlen(e->line) - 1)] = 0; /* "1 book"; an empty one says nothing */
		my.stage = ENTRY;
		return 1;
	}
	e->name = name_sum(ent_name(my.at), 32);
	e->folder = name_sum(ent_dir(my.at), 32);
	r = seek(ent_dir(my.at), ent_name(my.at));
	if (r <= 0)
		return r;
	if (folder) {
		my.dir.obj = my.file.obj;
		my.books = my.others = 0;
		if (f_readdir(&my.dir, 0) != FR_OK)
			return 1;
		my.stage = WITHIN;
		return 0;
	}
	e->size = f_size(&my.file) > 0x7fffffff ? 0x7fffffff : (uint32_t)f_size(&my.file);
	if (f_read(&my.file, buf, HEAD, &n) == FR_OK)
		find_author(e->who, n);
	return 1;
}

/* ---------- */

/* As the list draws it */
static void draw(const struct entry *e)
{
	int w = g_width(&f_body, e->who), x = (LCD_W - LINE_W) / 2;
	my.runs = (uint8_t)ui_text(&f_body, w > LCD_W - 8 ? 4 : (LCD_W - w) / 2, WHO_Y, LCD_W - 8, e->who, T->dim, 1);
	ui_center(*e->who ? PAGE_Y : ONLY_Y, &f_body, e->line, T->dim);
	if (e->size) { /* no folder */
		g_rect(x, LINE_Y, LINE_W, 2, T->line);
		if (e->turn)
			g_rect(x, LINE_Y, 1 + (int)e->percent * (LINE_W - 1) / 100, 2, T->accent);
	}
}

static int work(int top)
{
	int i = top - COVER_BOOK, r;
	if (top < 0) { /* the list is being drawn */
		if (my.stage == KNOWN && my.list == folder_rev && ~top >= COVER_BOOK)
			draw(&my.entry[~top - COVER_BOOK]);
		return IDLE;
	}
	if (i < 0)
		return FIND;
	if (art.begin || my.list != folder_rev) {
		memset(&my, 0, sizeof(my));
		my.list = folder_rev;
		my.chosen = i;
		my.y = LCD_H;
		art.begin = covers_wait = 0;
		return GO;
	}
	if (my.chosen != i) {
		my.chosen = i;
		my.y = my.stage == KNOWN ? TOP : LCD_H;
	}
	if (my.y < LCD_H) { /* a strip at a time, or a button would have to wait for all of it */
		app_draw(my.y, STRIP_H);
		my.y += STRIP_H;
		return GO;
	}
	const char *path = own_file("/");
	switch (my.stage) {
	case ENTRY:
		if (ui_scroll < SOON)
			return IDLE;
		__attribute__((fallthrough));
	case WITHIN:
		if (look(&my.entry[my.at]) && ++my.at >= nent)
			my.stage = OURS;
		return GO;
	case OURS:
	case CARDS: /* the places are on the card if the player could not write its own storage */
		r = my.stage == OURS ? seek(path, PLACES + 1) : path && *path == '1' && HAS(CARD) ? seek("/", PLACES + 1) : -1;
		if (r > 0 && f_size(&my.file) >= RECORDS * 512)
			my.stage = RECORD;
		else if (r && my.stage++ == CARDS)
			all_known();
		return GO;
	case RECORD:
		if (records())
			all_known();
		return GO;
	}
	if (my.runs && my.moved != ui_scroll && (ui_scroll > UI_REST || my.moved > UI_REST)) {
		my.moved = ui_scroll;
		app_draw(WHO_Y - 2, STRIP_H);
	}
	return IDLE;
}

COVER_HEAD(cover_book) = { COVER_MAGIC, work };
