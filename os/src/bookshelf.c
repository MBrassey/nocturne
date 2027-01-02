/* The shelf of Books (shelf.h). A book is its cover, as large as the display, or if it has none a solid of its own that turns when a button brings it;
 * a folder is a pile with the cover of the book that is on next in it. Below that stands who has written it, and how long it still takes at the pace of
 * this reader. See app.h and docs/dev/books.md. */
#include <string.h>
#include "app.h"
#include "ui.h"
#include "keys.h"
#include "library.h"
#include "player.h"
#include "fs.h"
#include "lang.h"
#include "codec.h"
#include "books.h"
#include "epub.h"
#include "blocks.h"
#include "bookcover.h"
#include "settings.h"

enum { FIND, READ };           /* its parts (shelf.h). READ looks into a book */
#define PART_FILE "NOCBSHL0APP"
#define PART_AT bookshelf_part
#define PART_MOST __bookshelf_part_most
#define PART_OF ".bookshelf_"

#define KIND BOOKS
static const char kind_name[] = "Books"; /* no #define: mklang.py would not see it */
#define HEAP 6144 /* after the names of the folder: a piece of a file */
#define mem ((uint8_t *)heap)
#define WINDOW 4096
#define PICTURE_Y 20 /* below the title: a cover has words of its own at its top */
static int sought_for(const char *key);
#define sought sought_for
#include "shelf.h"
#include "solid.h"

/* ---------- the books that have been read ---------- */

/* What the newest record of each says (books.h), in the file that own_file() names; then what is only in memory; and what the other storage may know from a
 * time when that was the place for it. That counts less */
#define MORE 0x80000000u          /* with the turn of a record */
static struct known {
	uint32_t name, dir, size, turn, place;
	uint32_t lines;               /* so many are left, if its pages have been counted, and it is still the same file */
	uint8_t percent;
} known[RECORDS / 2 + KEPT];
static int known_n;
static const struct known *last;  /* that was the last one: */
static uint32_t pace;             /* ms for a line, */
static uint8_t type;              /* the size of the letters, */
static uint32_t ways[BOOK_WAYS];  /* and the folders that lead to it */
static uint32_t recalled;         /* so many records have been looked at */
#define ALL (2 * RECORDS)

ALSO(FIND) static void learn(const struct head *h, uint32_t more, const struct book_record *r)
{
	static const uint8_t full[TYPES] = PAGE_LINES;
	if (!h->turn || known_n == sizeof(known) / sizeof(*known))
		return;
	struct known *k = &known[known_n++];
	k->name = h->name, k->dir = h->dir, k->size = h->size, k->turn = h->turn | more, k->place = h->place;
	k->lines = k->percent = 0;
	uint32_t pages = r ? r->pages / TYPES : 0, kind = r ? r->pages % TYPES : 0;
	if (r)
		k->percent = (uint8_t)r->percent;
	if (pages && r->page && r->page <= pages && kind == h->like[0] % TYPES)
		k->lines = (pages - r->page) * full[kind] + 1;
	if (last && k->turn <= last->turn)
		return;
	last = k;
	type = h->like[0] < TYPES * FONTS ? h->like[0] : 0;
	pace = r ? r->pace : pace;
	memset(ways, 0, sizeof(ways));
	if (r)
		memcpy(ways, r->way, sizeof(ways));
}

/* Eight records more. 1 = that was all */
ALSO(FIND) static int recall(void)
{
	static FIL f;
	const char *path = own_file(BOOK_PLACES);
	const struct book_record *r = (const void *)heap;
	uint32_t file = recalled / RECORDS;
	UINT n = 0;
	path = file ? other_file(path) : path;
	player_fill();
	if (recalled % RECORDS || (path && HAS(store_of(path)) && is_there(f_open(&f, path, FA_READ))))
		is_there(f_read(&f, heap, 8 * 512, &n));
	player_fill();
	if (once_more()) { /* from the beginning: after any failure files have to be opened again */
		recalled = (uint32_t)(known_n = 0);
		last = 0;
		return 0;
	}
	for (int i = 0; i < 4 && n == 8 * 512; i++, r += 2) { /* there are two of each, written in turn */
		uint32_t turn[2];
		for (int k = 0; k < 2; k++)
			turn[k] = r[k].sum == record_sum(&r[k]) ? r[k].h.turn : 0;
		const struct book_record *is = &r[turn[1] > turn[0]];
		if (!(turn[0] | turn[1]))
			n = 0; /* the others have never been written */
		else
			learn(&is->h, file ? 0 : MORE, is);
	}
	recalled = n && (recalled + 8) % RECORDS ? recalled + 8 : (file + 1) * RECORDS;
	for (int i = 0; recalled == RECORDS && i < KEPT; i++)
		learn(&books_kept.book[i].h, MORE, 0);
	return recalled >= ALL;
}

/* ---------- what is in the book ---------- */

static struct { uint8_t code, unit; uint32_t t0, t1; } b;
static int at(uint32_t o) { return o < b.t1 ? mem[o] : -1; }
#define LOADED ALSO(READ)
#define LOADED_CONST CONST(READ)
#define TEXT_HERE ALSO(READ)
#define TEXT_CONST CONST(READ)
#include "booktext.h"

#define LINES 64      /* the author is looked for in so many lines at the beginning, */
#define NAME_MOST 64  /* and a name has at most so many letters */
#define WHO_MOST 96   /* bytes */
#define TITLE_MOST 128
#define PARAGRAPH 48  /* bytes; no heading has a line as long as that */
#define LINE_W (LCD_W - 12) /* so wide are the lines on the page */
static struct {
	char who[WHO_MOST];
	uint32_t w, bytes;  /* how wide so many bytes of the text are, */
	uint32_t size;      /* and how many it has */
	int percent;        /* of it have been read, */
	char takes[TR_ROOM]; /* and so long it still takes */
	uint8_t small;      /* the letters of its title */
} book;

/* The next line with something in it, or its beginning. Returns how many bytes that is, 0: there is none. What it takes up is measured */
ALSO(READ) static int get_line(uint32_t *o, char *s, int most)
{
	int n = 0, gap = 0;
	uint32_t c, from = *o, to = from;
	while ((c = next(o)) && (c != '\n' || !n))
		if (c == ' ' || c == 0xa0 || c == '\n') {
			gap = n;
		} else if (c != NOTHING) {
			int k = put_utf8(s, gap ? put_utf8(s, n, most, ' ') : n, most, c);
			gap = 0;
			to = k > n ? *o : to;
			n = k;
		}
	s[n] = 0;
	book.w += (uint32_t)g_width(&f_body, s);
	book.bytes += to - from;
	return n;
}

/* What stands before a name, or alone in the line above it; what stands there with a colon; and what no name begins with */
static const char by[] CONST(READ) = "BY\0VON\0PAR\0POR\0DI\0DOOR\0AF\0AV\0PRZEZ\0";
static const char author[] CONST(READ) = "AUTHOR\0AUTOR\0AUTEUR\0AUTORE\0\u0410\u0412\u0422\u041e\u0420\0\u4f5c\u8005\0";
static const char other[] = "THE\0A\0AN\0DER\0DIE\0DAS\0EIN\0EINE\0LE\0LES\0UN\0UNE\0UNA\0LOS\0TABLE\0ALL\0PART\0BOOK\0VOLUME\0";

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

/* With one of these a surname begins. Another small word, or a comma, stands between two people, each with two names at least */
static const char of[] = "DE\0LA\0LE\0VON\0VAN\0DER\0DEN\0DEL\0DI\0DA\0DOS\0DU\0AF\0AV\0ZU\0BIN\0AL\0EL\0\u0424\u041e\u041d\0\u0414\u0415\0";

/* How many people that may be. 0 = it is no name, as "The Hobbit", "Pride and Prejudice" or "Emma"; and letters without capitals tell nothing */
static int people(const char *s)
{
	int n = 1, names = 0;
	if (after(other, s, 0))
		return 0;
	for (;;) {
		const char *p = s;
		uint32_t c = g_next(&p), is_small = lower(c) == c, last = 0;
		if (!c || c == '(') /* the years of a life */
			return names < 2 ? 0 : n;
		int apart = is_small && !after(of, s, 0);
		names += !is_small;
		while (*s && *s != ' ')
			last = (uint8_t)*s++;
		s += *s == ' ';
		if (!apart && last != ',')
			continue;
		if (names < 2)
			return 0;
		n++;
		names = 0;
	}
}

static int named(char *to, const char *s)
{
	int n = people(s);
	return n && take_name(to, s, n > 1);
}

/* A word up to `end` becomes its first letter, "Jean-Jacques" both of them: J.-J. Returns its new end */
static char *initial(char *s, const char *end)
{
	int n = 0;
	for (const char *p = s, *next = s; p < end; p = next) {
		n = g_next(&next) == '-' ? 0 : n + 1;
		if (n == 2)
			*s++ = '.';
		while (n < 2 && p < next)
			*s++ = *p++;
	}
	return s;
}

/* A name that is too wide gets initials, from its beginning on, until it has room: J. W. von Goethe, G. García Márquez. The surname stays, and so does
 * all of it where that comes first */
static void with_initials(char *who)
{
	const char *end;
	if (people(who) != 1 || set.language == HUNGARIAN)
		return;
	for (char *s = who; g_width(&f_body, who) > LINE_W && (end = strchr(s, ' ')) && !after(of, s, 0); s++) {
		s = initial(s, end);
		memmove(s, end, strlen(end) + 1);
	}
}

/* A title has two lines. If it needs more, its letters are smaller */
static void set_title(const char *s)
{
	book.small = !set_lines(s, &f_bold, 2);
	if (book.small)
		set_lines(s, &f_body, 2);
}

/* "Chapter 1", "III. The Storm", "12". 1984 may be a title. */
ALSO(READ) static int heading(const char *s)
{
	char head[4];
	const char *p = s;
	while ((unsigned)(*p - '0') < 10)
		p++;
	if (p > s)
		return p < s + 4 && (!*p || *p == '.');
	while (*p == 'I' || *p == 'V' || *p == 'X')
		p++;
	if (p > s && (!*p || *p == '.' || *p == ' '))
		return 1;
	for (int i = 0; i < 4; i++)
		head[i] = (char)g_plain(g_next(&s));
	for (p = chapter_words; *p; p += 4)
		if (!memcmp(p, head, 4))
			return 1;
	return 0;
}

/* Its title and its author, as tools/book.py writes them; or the author behind "Author:" or "by"; or the line below the title looks like a name, and then the
 * text begins soon. Returns the title, if there is one that says more than the name of the file. */
ALSO(READ) static int read_head(char *title)
{
	char s[TITLE_MOST], below[WHO_MOST];
	int first = 0, found = 0, sure, len, done = 0;
	*title = 0;
	if (!text_code(text_begins(), 0, 1))
		return 0;
	uint32_t o = b.t0;
	for (int i = 0; i < LINES && (len = get_line(&o, s, sizeof(s))); i++) {
		wdt_feed(); /* all of them take longer than a song can wait */
		if (done)
			continue;
		int marked = *s == '#', begins = marked || heading(s);
		if (!i && s[1] == ' ' && marked && !heading(s + 2)) {
			strcpy(title, s + 2);
			found = 1;
		}
		if (i == 1 && !memcmp(s, "#### ", 5) && take_name(book.who, s + 5, 1)) {
			done = 1;
			continue;
		}
		const char *rest = after(author, s, 1);
		sure = !!rest;
		if (!sure && i && i < 12)
			rest = after(by, s, 0);
		if (rest) {
			if (!*rest && get_line(&o, s, sizeof(s)))
				rest = s;
			if (take_name(book.who, rest, sure)) {
				done = 1;
				continue;
			}
		}
		if (!i) {
			first = len < NAME_MOST && !begins;
		} else if (i == 1) {
			first = first && !begins && named(below, s);
		} else if (first && (begins || len >= PARAGRAPH)) {
			strcpy(book.who, below); /* unless something better comes */
			first = 0;
		} else if (i > 3) {
			first = 0;
		}
	}
	return found;
}

/* Is that only what its file is called? Then it says no more than what was read from there, and that without the author: title_of() */
ALSO(READ) static int is_its_name(const char *title)
{
	char s[256];
	book_name(s, sizeof(s), one.name);
	return same_name(s, title);
}

/* The title without the author, who stands below it: many books call themselves "Title - Author" or "Author - Title" */
ALSO(READ) static char *only_title(char *title)
{
	for (char *p = title; (p = strchr(p, ' ')); p++) {
		if (p[1] != '-' || p[2] != ' ')
			continue;
		*p = 0;
		if (same_name(p + 3, book.who))
			return title;
		if (same_name(title, book.who))
			return p + 3;
		*p = ' ';
	}
	return title;
}

/* ---------- the files ---------- */

static FIL file;
static uint8_t is_open;
static uint32_t shown, shown_n;   /* the cover: where it is in the file, and so many rows of blocks */
static char path[BOOK_PATH];      /* of the book that is chosen, or of the one that lies on top of a pile */
#define ACROSS (LCD_W / 4)        /* blocks */
#define ROW_BYTES (ACROSS * sizeof(struct block))
static uint8_t wanted;            /* nobody has looked for the cover of this EPUB yet. It is to go beside the book (1), or to the other storage (2) */
static char draft[16];            /* it is being made, and `file` is open for that (bookcover.h) */
#define PASSING 500               /* ms */
static uint32_t came;             /* when this book was chosen */

static void shut(void)
{
	if (is_open)
		f_close(&file);
	if (*draft)
		f_unlink(draft);
	*draft = 0;
	is_open = broke = 0;
	mem_n = shown_n = 0;
}

/* This file is open now */
ALSO(READ) static int open_file(const char *its)
{
	if (is_open)
		f_close(&file);
	player_fill();
	is_open = (uint8_t)is_there(f_open(&file, its, FA_READ));
	mem_n = 0;
	player_fill();
	return is_open;
}

/* So many bytes of the file, together in memory, or 0 */
ALSO(READ) static const uint8_t *have(uint32_t at_, uint32_t n)
{
	uint32_t skip = at_ - mem_at;
	if (skip > mem_n || n > mem_n - skip) {
		UINT got = 0;
		player_fill();
		mem_at = at_ & ~511u;
		if (!is_there(f_lseek(&file, mem_at)) || !is_there(f_read(&file, mem, WINDOW, &got)))
			got = 0;
		mem_n = got;
		player_fill();
	}
	skip = at_ - mem_at;
	return skip <= mem_n && n <= mem_n - skip ? mem + skip : 0;
}

/* What was made of this book (epub.h) is open now: what lies beside it, or in the other storage */
ALSO(READ) static int open_made(int epub, int away)
{
	char *end = strrchr(path, '.'), was[8];
	strcpy(was, end);
	strcpy(end, epub ? MADE_END : COVER_END);
	if (away) /* only the path in a folder of the reader may be longer than `scratch` */
		path_join(scratch, AWAY(path), path_name(path));
	int is = open_file(away ? scratch : path);
	strcpy(end, was);
	return is;
}

/* There is perhaps its text, and then its cover. size: that of the EPUB, or 0 if nobody knows. Returns how long the text is; and the file is open */
ALSO(READ) static uint32_t made_of(uint32_t size)
{
	int epub = same_name(strrchr(path, '.'), ".epub");
	wanted = (uint8_t)(epub && !can_write(store_of(path)) ? 2 : epub);
	shown = 0;
	for (int away = 0, most = epub && HAS(!store_of(path)) ? 1 : 0; away <= most; away++) { /* there are two storages, if both are there */
		if (!open_made(epub, away))
			continue;
		struct made_from is;
		uint32_t end = (uint32_t)f_size(&file) - sizeof(is);
		const uint8_t *p = f_size(&file) >= sizeof(is) ? have(end, sizeof(is)) : 0;
		if (!p)
			continue;
		memcpy(&is, p, sizeof(is));
		if (memcmp(is.mark, MADE_MARK, epub ? 4 : 3) || is.length > end || (size && is.size != size)) /* a cover alone is always good */
			continue;
		shown_n = (end - is.length) / ROW_BYTES;
		shown = end - shown_n * ROW_BYTES;
		wanted = (uint8_t)(epub && is.length && is.length == end ? 1 + away : 0); /* otherwise it has one, or none was to be found */
		return is.length;
	}
	return 0;
}

/* What is known of a book */
ALSO(FIND) static const struct known *known_as(const char *name, uint32_t dir, uint32_t size)
{
	const struct known *is = 0;
	uint32_t sum = name_sum(name, 32);
	for (const struct known *k = known; k < known + known_n; k++)
		if (k->name == sum && (k->dir == dir || k->size == size) && (!is || k->turn > is->turn))
			is = k;
	return is;
}

/* The one that was read last there; if that is over, what follows it; or the first */
ALSO(FIND) static int on_next(char *to)
{
	char was[256];
	int books = 0, over = 0;
	uint32_t best = 0, dir = name_sum(scratch, 32);
	*to = 0;
	for (int round = 0; round < 2; round++) {
		DIR d;
		if (!is_there(f_opendir(&d, scratch)))
			break;
		while (next_one(&d)) {
			if (fno.fattrib & AM_DIR) {
				one.folders = 1;
				continue;
			}
			if (round) {
				if (name_cmp(fno.fname, was) > 0 && (!strcmp(to, was) || name_cmp(fno.fname, to) < 0))
					strcpy(to, fno.fname);
				continue;
			}
			books++;
			const struct known *k = known_as(fno.fname, dir, (uint32_t)fno.fsize);
			if (k ? k->turn > best : !best && (!*to || name_cmp(fno.fname, to) < 0)) {
				strcpy(to, fno.fname);
				best = k ? k->turn : 0;
				over = k && k->percent == 100;
			}
		}
		f_closedir(&d);
		if (!over)
			break;
		strcpy(was, to);
	}
	return books;
}

/* The folder of the book that was read last is looked for, and there the book. letters: SOUGHT */
ALSO(FIND) static int sought_for(const char *key)
{
	uint32_t place, sum;
	memcpy(&place, key, 4);
	if (key[4] == 'f') {
		int is = name_sum(key + KEY, 32) == last->name && name_sum(dir_of(place), 32) == last->dir;
		if (is && last->percent == 100) /* that is over */
			moves = ONWARD;
		return is;
	}
	if (!reaches(dir_of(place), key + KEY))
		return 0;
	sum = name_sum(scratch, 32);
	int leads = sum == last->dir;
	for (int i = 0; i < BOOK_WAYS; i++)
		leads |= sum == ways[i];
	if (!leads)
		return 0;
	strcpy(cwd, scratch);
	pass.place = -2;
	return -1;
}

/* ---------- what is chosen ---------- */

/* `nocturne add` names a book "Title - Author", but many have it the other way round: then what comes last is no name, and what comes first is one.
 * Returns the title. It is always there, as the part has less room */
static __attribute__((noinline)) char *title_of(char *s)
{
	char *first = 0, *last = 0;
	for (char *p = s; (p = strchr(p, ' ')); p++)
		if (p[1] == '-' && p[2] == ' ') {
			last = p;
			first = first ? first : p;
		}
	if (!last)
		return s;
	if (named(book.who, last + 3)) {
		*last = 0;
		return s;
	}
	*first = 0;
	if (named(book.who, s))
		return first + 3;
	*first = ' ';
	return s;
}

ALSO(FIND) static void set_name(void)
{
	char s[256];
	memset(&book, 0, sizeof(book));
	if (one.is_folder) {
		set_title(one.name);
		return;
	}
	book_name(s, sizeof(s), one.name);
	set_title(title_of(s));
	with_initials(book.who);
}

static uint32_t bytes;            /* so long is its file; 0 = that is not known */

ALSO(READ) static void tell_time(int minutes)
{
	char *to = book.takes;
	if (book.percent >= 100) {
		tr_num(to, "_% read", 100);
	} else if (!minutes) {
		strcpy(to, tr(one.begun ? "" : "New"));
	} else if (minutes < 60) {
		tr_num(to, one.begun ? "_ min left" : "_ min", (uint32_t)minutes);
	} else if (one.begun && minutes >= 600) {
		tr_num(to, "_ h left", (uint32_t)(minutes + 30) / 60);
	} else {
		tr_num(to, one.begun ? "_ h _ min left" : "_ h _ min", (uint32_t)minutes / 60);
		tr_num(to, to, (uint32_t)minutes % 60);
	}
}

/* How far it has been read, and how long it still takes */
ALSO(READ) static void reckon(const struct known *k)
{
	static const uint8_t takes[TYPES * FONTS] = PAGE_TAKES;
	float lines = book.bytes ? (float)book.size * (float)takes[type] / 100 * (float)book.w / (float)book.bytes / LINE_W : 0, part = 0;
	if (k) {
		part = k->percent ? (float)k->percent / 100 : book.size ? (float)k->place / (float)book.size : 0;
		part = part > 1 ? 1 : part;
		lines = k->lines && k->size == bytes ? (float)k->lines : lines * (1 - part);
	}
	book.percent = (int)(part * 100 + .5f);
	one.begun = !!k;
	tell_time((int)(lines * (float)(pace - PACE_LEAST < PACE_MOST - PACE_LEAST ? pace : PACE_USUAL) / 60000 + .99f));
}

static const struct known *before; /* it has been read before */

/* Its file goes to `path`. 0 = there is none */
ALSO(FIND) static int its_file(void)
{
	before = 0;
	bytes = wanted = 0;
	if (one.is_folder) {
		char name[256];
		if (!reaches(file_dir, one.name))
			return 0;
		one.inside = on_next(name);
		one.plays = one.inside || one.folders;
		path_join(path, scratch, name);
		return *name;
	}
	if (!entry_of(nth))
		return 0;
	bytes = (uint32_t)fno.fsize;
	before = known_as(one.name, name_sum(file_dir, 32), bytes);
	path_join(path, file_dir, one.name);
	return 1;
}

/* It is looked into. 1 = it has a cover */
PART(READ) static int look_in(void)
{
	HERE(READ);
	char title[TITLE_MOST];
	int epub = same_name(strrchr(path, '.'), ".epub");
	if (one.is_folder) {
		made_of(0);
		return shown_n > 0;
	}
	if (epub) {
		book.size = made_of(bytes);
	} else {
		book.size = open_file(path) ? bytes : 0;
	}
	uint32_t text = book.size ? book.size : epub ? shown : 0; /* an EPUB that was never opened may tell its title and author before the cover */
	if (text && have(0, 1)) {
		b.t1 = mem_n < text ? mem_n : text;
		if (read_head(title) && !is_its_name(title))
			set_title(only_title(title));
		with_initials(book.who);
	}
	reckon(before);
	if (!epub)
		made_of(0);
	return shown_n > 0;
}

/* ---------- the cover of an EPUB ---------- */

/* 0 = it can't be made, not even begun */
ALSO(READ) static int make_begins(void)
{
	int away = wanted - 1, store = away ^ store_of(path);
	if (!can_write(store))
		return 0;
	if (away)
		f_mkdir(AWAY(path));
	strcpy(draft, &"1:A02BOOKS.TMP"[store ? 0 : 2]); /* as the one of a text: epubapp.c */
	is_open = f_open(&file, draft, FA_READ | FA_WRITE | FA_CREATE_ALWAYS) == FR_OK;
	codec_lend();
	return is_open && load("NOCBCOVRCOD", codec_place, CODEC_PLACE) && bookcover.begin(path, &file);
}

/* A little of the work, as long as nothing is to be heard: the solid turns meanwhile, and then the cover dawns. A song takes the place of all that
 * without asking, and so may whatever was drawn over this page: then it begins anew. Nothing is done for a book that is only passed */
PART(READ) static void make(void)
{
	HERE(READ);
	int at_work = *draft && !again && quiet() && maker();
	if (!at_work)
		shut();
	if (!quiet() || clock_ms() - came < PASSING)
		return;
	int r = at_work ? bookcover.on() : -!make_begins();
	if (!r)
		return;
	shut();
	if (r > 0 && bookcover.put(path, wanted - 1))
		stage = SEARCH; /* it is looked into once more */
	wanted = 0;
}

/* ---------- on the display ---------- */

static int name_y(void) { return HIGH - (one.begun ? 47 : 40) - LINE_H * (one.lines - 1 + (*book.who != 0)); }

/* A book without a cover has a solid, always the same one. The button that brings it sets it in motion, to where the hand goes, and it comes to rest soon */
#define SPINS 3000                /* ms */
static int from_left;
static void emblem(int y)
{
	int t = (int)(clock_ms() - came), r = y / 2 - 14;
	float left_ = t < SPINS ? 1 - (float)t / SPINS : 0;
	int spin = (int)(26000 * left_ * left_ * left_), bright = t < 300 ? t * 16 / 300 : 16;
	uint32_t sum = name_sum(one.name, 32);
	solid((int)((sum >> 8) % SOLIDS), WIDE * 8, (y + 12) * 8, (r > 30 ? 30 : r) * 16, 3000 + (from_left ? -spin : spin), 2600, 0, bright);
}

static void words(void)
{
	int y = name_y(), middle = (y + 8) / 2;
	ui_names(*cwd ? path_name(cwd) : kind_name, T->dim);
	if (flies)
		put_large(middle);
	else if (!light && stage == REST && one.is_folder)
		g_sign(&i_folder, (WIDE - i_folder.w) / 2, middle - i_folder.h / 2, T->accent);
	else if (!light && stage == REST)
		emblem(y);
	for (int i = 0; i < one.lines; i++, y += LINE_H)
		ui_text(book.small ? &f_body : &f_bold, 6, y + book.small, LINE_W, one.line[i], T->text, 0);
	if (*book.who) {
		ui_text(&f_body, 6, y + 1, LINE_W, book.who, book.small ? T->dim : T->text, 0);
		y += LINE_H;
	}
	if (one.is_folder && (one.inside || !one.plays))
		tr_num(book.takes, one.inside == 1 ? "_ book" : "_ books", (uint32_t)one.inside);
	ui_text(&f_body, 6, y + 1, WIDE - 32, book.takes, T->dim, 0);
	if (one.plays)
		ui_button(WIDE - 23, y, &k_play, 0);
	if (one.begun) {
		int way = WIDE - 14;
		g_rrect(6, HIGH - 7, way, 3, 1, T->line);
		g_rrect(6, HIGH - 7, book.percent < 100 ? 1 + (way - 1) * book.percent / 100 : way, 3, 1, T->accent);
	}
	scroll_bar(nth - 1, 1, all);
}

/* The page with the cover: from its top on. What the words cover is hardly to be seen anyway */
PART(READ) static void picture(void)
{
	HERE(READ);
	again = 0;
	for (int y = 0, from = one.is_folder ? PILE_Y : PICTURE_Y; y < LCD_H; y += STRIP_H) {
		if (pressed()) { /* it is drawn again after that, or another one */
			again = 1;
			return;
		}
		int row = (y - from) / 4, above = row < 0 ? -row : 0, n = (int)shown_n - row < STRIP_H / 4 ? (int)shown_n - row : STRIP_H / 4;
		n -= above;
		row += above;
		const uint8_t *p = n > 0 ? have(shown + (uint32_t)row * ROW_BYTES, (uint32_t)n * ROW_BYTES) : 0;
		for (int i = 0; i < LCD_W * STRIP_H; i++) /* a low one ends before the display does */
			strip[i] = ground(y + i / LCD_W);
		for (int i = 0; p && i < n * ACROSS; i++, p += sizeof(struct block)) {
			struct block is;
			uint16_t colour[8], *to = strip + (above + i / ACROSS) * 4 * LCD_W + i % ACROSS * 4;
			memcpy(&is, p, sizeof(is));
			for (uint32_t k = 0; k < 8; k++)
				colour[k] = g_mix(is.a, is.b, (int)cover_mix(k));
			for (int k = 0; k < 4; k++, to += LCD_W) {
				uint32_t bits = (is.mix[k * 3 / 2] | (uint32_t)is.mix[k * 3 / 2 + 1] << 8) >> (k & 1 ? 4 : 0);
				for (int x = 0; x < 4; x++, bits >>= 3)
					to[x] = colour[bits & 7];
			}
		}
		send(y, STRIP_H);
	}
}

/* ---------- the program ---------- */

/* What comes before a cover */
PART(FIND) static void find(void)
{
	HERE(FIND);
	if (stage == HEAD) {
		int is = its_file();
		if (key_inject || once_more()) /* a button comes first; and then this one again, if it stays */
			return;
		stage = is ? SEARCH : REST;
		again = !is;
		return;
	}
	if (recalled < ALL) {
		if (!recall())
			return;
		if (!last && letters == SOUGHT)
			letters = 0;
	}
	if (look_through() && !once_more()) {
		arrived();
		came = clock_ms();
	}
}

static int key(int k);

static void tick(void)
{
	int was = stage;
	look_around();
	if (stage != was) { /* perhaps with another card, which knows places of its own */
		recalled = (uint32_t)(known_n = 0);
		last = 0;
	}
	flies = flies && all > 1 && keys_down();
	if (broke && stage != FOLDER && stage != OVER)
		once_more();
	if (stage == REST && wanted && need(READ))
		make();
	if (stage == FOLDER || (stage == HEAD && !flies)) {
		if (need(FIND))
			find();
		if (eager && stage != FOLDER)
			key(KEY_PLAY);
	} else if (stage == SEARCH) {
		if (!need(READ))
			return;
		int is = look_in();
		if (once_more())
			return;
		stage = is ? DAWN : REST;
		again = 1; /* now with who has written it, and how long it takes */
	} else if (stage == DAWN || (stage == REST && again && light)) {
		light += stage == DAWN ? 4 : 0;
		if (need(READ))
			picture();
		if (light >= 16)
			stage = REST;
	} else if (stage == REST && again) {
		plate();
	} else if (stage == REST && !light && !one.is_folder && clock_ms() - came < SPINS + 100) {
		empty(STRIP_H, name_y());
	}
}

PART(FIND) static int answer(int k)
{
	HERE(FIND);
	if (k >= KEY_AGAIN)
		return again_here();
	if (k == KEY_BACK && !*cwd)
		return 0;
	if (too_early(k) || stage == OVER)
		return 1;
	if (k == KEY_PLAY && !one.is_folder) {
		app_next = NEXT_APPS(APP_BOOKS, APP_BOOKSHELF);
		leave();
	} else if (k == KEY_PLAY || k == KEY_BACK || k == KEY_NEXT || k == KEY_PREV || k == KEY_DOWN || k == KEY_MENU) {
		from_left = k == KEY_MENU || k == KEY_PREV || k == KEY_BACK;
		go(k);
		came = clock_ms();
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

PART(FIND) static void where_to(void)
{
	HERE(FIND);
	app_next = 0;
	colours();
	if (!*file_name) /* it was not here before: the one that was read last */
		letters = SOUGHT;
	look_where();
}

static int open(void)
{
	app_full = 1;
	if (!need(FIND))
		return 0;
	where_to();
	begin();
	return 1;
}

static void close(void)
{
	shut();
	stage = OVER;
}

APP_HEAD app_bookshelf = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 1 };
