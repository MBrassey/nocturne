/* EPUB: the first time such a book is opened, this makes the text from it that Books reads. See app.h; docs/dev/epub.md tells more.
 *
 * An EPUB is a zip file with pages of HTML. What counts of it goes into a draft first, a file at the top of the storage: what its papers say, then the pages,
 * paragraph after paragraph. Once all of it is known it is decided what a chapter is, which note belongs to which paragraph and what nobody needs, and
 * the text is written. What it looks like then is the work of tools/book.py, and this follows it closely: whoever changes one looks at the other.
 *
 * The text is whole, or it does not count: its last bytes say so (epub.h).
 *
 * The program is larger than its place in memory. Four parts of it take turns there, behind what is always needed: one for the papers (epub_papers.h), one
 * for the pages (epub_page.h), one that puts the book in order (epub_order.h) and one that writes it (epub_write.h). The first two share what unpacks
 * the files and reads the marks in them (unpack.h, epub_mark.h). The others lie over that, too. They do not know each other: the linker makes sure. */
#include <stddef.h>
#include <string.h>
#include "app.h"
#include "library.h"
#include "settings.h"
#include "ui.h"
#include "keys.h"
#include "player.h"
#include "bits.h"
#include "load.h"
#include "lang.h"
#include "ff.h"
#include "fs.h"
#include "diskio.h"
#include "codec.h"
#include "air.h"
#include "tapes.h"
#include "chime.h"
#include "epub.h"
#include "style.h"
#include "alarm.h"
#include "hw.h"

enum { PAPERS, PAGES, ORDER, WRITING };
static uint8_t part_in; /* the one that is there, + 1 */
#define ALWAYS inline __attribute__((always_inline))
#ifdef SIM
void sim_must(int ok, const char *what);
void sim_work(unsigned us); /* what takes the player time takes the simulator's clock some, too */
#define PART(which) __attribute__((noinline))
#define ALSO(which)
#define CONST(which)
static int at_work; /* so many functions of a part are running: no other part may take its place meanwhile */
static void leaves(const int *here) { at_work -= *here; }
#define RUNS_IF(there, what) sim_must(there, what); __attribute__((cleanup(leaves), unused)) const int here_ = (at_work++, 1)
#define HERE(which) RUNS_IF(part_in == which + 1, "a part of the program for EPUB that is not there")
#define SHARED
#define SHARED_CONST
#define SHARED_HERE() RUNS_IF(part_in == PAPERS + 1 || part_in == PAGES + 1, "what the parts for EPUB share is not there")
#define SPENT(cycles) sim_work((unsigned)(cycles) / 96)
#else
#define PART(which) __attribute__((noinline, section(".epub_" #which))) /* a function that others call, */
#define ALSO(which) __attribute__((section(".epub_" #which)))           /* one for the part itself, */
#define CONST(which) __attribute__((section(".epub_" #which "_const"))) /* and its tables */
#define HERE(which) (void)0
#define SHARED __attribute__((noinline, section(".epub_shared")))
#define SHARED_CONST __attribute__((section(".epub_shared_const")))
#define SHARED_HERE() (void)0
#define SPENT(cycles) (void)0
#endif
#define WORD(which, s) ({ static const char word_[] CONST(which) = s; word_; }) /* a text goes with the part that needs it */

#define NEAR 9
#include "png.h"
#define BORROWS __attribute__((noinline))
#include "borrow.h"

/* ---------- what is going on ---------- */

/* What comes next. The papers: memory; the list of the files in the archive; the paper that leads to the main one; that is read; the main one; what is
 * locked is read; the main one is; the order of the pages; where they are; the lists of contents, of the new and the old form. The pages: one begins; and
 * goes on. Then all is put in order: see epub_order.h and epub_write.h. */
enum {
	MEMORY, LIST, PAPER, FIRST, MAIN, LOCKS, PACKAGE, FIND, FILES, NEW_LIST, OLD_LIST,
	PAGE_BEGINS, PAGE_READ,
	ROOM, GATHER, CONTENTS, HEADS, OWN_LISTS, RANKS, WRITE, DONE
};
enum { DAMAGED = 1, LOCKED, NO_ROOM, NO_PLACE, UNREAD, LARGE, TAPE, PICTURES }; /* why it can't be made */
enum { PAGE = 1, LIST_NEW = 2, LIST_OLD = 4 }; /* what a file in the archive is */
#define NONE ~0u

struct member { uint32_t at, packed; };                      /* a file in the archive: where its head is, and how many bytes of it follow */
struct page_at { uint32_t sum, piece; struct member file; }; /* a page: a sum of its path; where that is in the draft */

static struct {
	uint8_t stage, why;
	uint8_t round;
	uint8_t shared;         /* what the first two parts share has been brought since this began: part() */
	uint32_t size, sum;     /* of the EPUB, and what its last bytes add up to */
	uint32_t at, nth;       /* so far has something been looked through, */
	uint32_t got_at, got;   /* and this of it is in memory */
	uint32_t list, files;   /* the list of files begins there; so many are in it */
	uint32_t before;        /* bytes before the archive */
	struct member locks, main, spare;
	struct page_at contents[2]; /* the lists of contents: the new form, and the old one */
	uint32_t items, pages, pages_at; /* files that the main paper names; those that are pages, and where the list of them is in the draft */
	uint32_t packed, done, packed_now; /* bytes of all pages in the archive, of those that have been read, and of this one */
	uint32_t lists_at, pieces_at; /* the list of contents begins there, and the first page */
	uint32_t entries, titles; /* so many are in the lists of contents, and among the pieces of the pages */
	uint32_t begun, over;   /* the lines of Project Gutenberg that stand before and behind a book have been there: how far the draft was */
	uint32_t draft_at;      /* the draft goes on there */
	uint32_t out_at, out;   /* what is in `out`: from there on in its file; so many bytes */
	uint32_t memory;        /* what it depends on, see around_it() */
} job;

static uint8_t failed;          /* the storage did not answer */
static uint8_t tries;

static FIL epub, draft, text;

/* The draft is made of pieces, each at a multiple of 4. v: some of the cover. What the papers say: I: a file in the archive; R: a page, in the order of
 * the book; N, L: one that is the list of contents of the old form; or that is locked; t, a: the title, an author; C: an entry of the list of contents.
 * Then the book: p: a paragraph; h: a heading; g, r: empty space, a rule; i, e: here is, or ends, what has this name. */
struct piece { uint8_t kind, level; uint16_t bytes; uint32_t sum; char text[]; };
/* In the level of a heading or a paragraph: there are marks in it; it is as good as only links; the next piece belongs to it */
enum { MARKED_ = 16, ALL_LINKS = 32, GOES_ON = 64 };
enum { HAS_END = 1, NEW_PAGE = 2, LINKS = 4, BEHIND = 8 }; /* and in that of `i`: a list of links was here; the paragraph before it ends with this name */

/* In its text: where a link was that may lead to a note, how sure that is (0 = it leads back from one), and where it leads; then what was to be read there,
 * and the end of that. And what is between two columns of a table. '\n' is a new line in a paragraph */
enum { MARK = 1, MARK_END, CELL };
#define SUM_BYTES 6
#define MARK_BYTES (2 + SUM_BYTES)
#define HEADING 99 /* letters: the player takes no longer line for a heading */
#define SENTENCE 24 /* a heading with more says something, even if nothing follows it */
#define TOLD 40 /* a line with more is no title of a list */
#define MOTTO 60 /* more than that, in a paragraph among links, are a text */


#define PARA 1536               /* bytes of a paragraph that are in memory at a time */
#define COVER_PIECE 1024        /* and of the cover */
#define DEPTH 48                /* elements within each other */
#define VIEW 2560
struct element { uint16_t name; char what; uint8_t state; uint16_t from, nth; uint32_t sum; };
enum { SPAN = 4, SURE = 8, BACK = 16, WITHIN_ROW = 32, QUIET = 128 }; /* its state. The lowest bits: what a link is */
struct sight { uint32_t at, have; uint8_t in[VIEW]; }; /* a part of the draft */

/* ---------- when it is put in order ---------- */

/* All of it is in tables, made of the slabs that were the store. */
#define ROOMS 128
#define PRINTED (1u << 31)       /* of a note: it has been written */
/* A place that something leads to: its name; where it is in the draft (+ 1: that has an end; + 2: a note, and it stands elsewhere) */
struct key { uint32_t sum, at; };
struct found { uint32_t at, entry; uint8_t listed, how; uint16_t nothing; }; /* what an entry of the list of contents says of the piece there */
enum { IS_HEADING, IS_NAME, HAS_TITLE, COMES_BEFORE, NOTHING }; /* the last one: it is no heading for all that is known */
struct head { uint32_t at, sum, both, entry; uint8_t level, listed, state, rank; };
/* its state: a paragraph follows, before another heading does; nothing is between it and the heading before; it wants a name; it is one; its words are
 * those of the entry; it stands before the piece there; it goes; it goes if the next piece is a heading, too, and later: a sentence stays as a paragraph */
enum { FOLLOWED = 1, NEXT_TO = 2, WANTS = 4, NAMES = 8, BY_ENTRY = 16, BEFORE = 32, GONE = 64, IF_NEXT = 128, SAYS = 128 };
enum { TWO_LINES = 16 };          /* in its level: the first line wants a name, and the others are that */
#define FRONT 12                 /* pieces at the beginning among which the name of the book may be */
#define CUTS 16
#define HERE_MOST 24
#define NOTE 1000                /* letters; a longer footnote stays where it was */
#define LONG (2 * HEADING + 2)   /* letters of a title that are compared */

struct order {
	uint8_t *room[ROOMS];
	uint32_t keys, founds, heads;    /* there is room for so many */
	uint32_t nfound, nheads, nkeys;
	uint32_t at, round;              /* so far has the draft been looked through */
	uint32_t last;                   /* the last paragraph or heading */
	uint32_t k;                      /* the next one of `found` or `head` */
	uint32_t the_end;                /* "The End" is there */
	uint32_t gaps, paragraphs, letters;
	uint32_t unknown;                /* from there on there was no room for more headings */
	struct { uint32_t at; uint16_t lines; } front[FRONT]; /* which lines of these go */
	uint32_t fronts, texts;
	uint32_t both;                   /* the letters of the last heading, for that of the next one */
	uint8_t direct;                  /* that was the last piece */
	uint8_t writes;                  /* the text has been begun */
	uint8_t says_by;                 /* the last one of `front` says "by", and nothing else is left of it */
	uint32_t here[HERE_MOST], nhere; /* what leads to this piece */
	struct { uint32_t from, to; } cut[CUTS]; /* a list of the chapters */
	uint32_t cuts;
	uint32_t own[4];                 /* sums of the title, and of its first part, and of the author, and of the first and last name of that */
	uint16_t a[LONG], b[2 * LONG];   /* two titles as letters */
	char title[256], author[256];
	uint8_t sign[48];                /* of the headings of each rank: so many # */
	uint32_t ranked;                 /* so many of them have one */
	/* a list of the chapters */
	uint32_t run, run_to, lines, right, lines_to, right_to, top, since, shorts, longs, away, told, other;
};

static union {
	struct { /* while files of the archive are read */
		struct tables tables;
		uint16_t fast[1 << NEAR];
		uint8_t length[LENGTHS], in[SLAB];
		char value[512];        /* of an attribute */
		char base[256], to[256]; /* the path of the file, and of another one */
		char now[PARA + 16];    /* the paragraph; behind it, the mark of a link may have to go */
		struct element open[DEPTH];
	};
	struct { /* and when the book is put in order */
		struct sight near, far;
		struct order o;
	};
} m;
static uint8_t out[2048] __attribute__((aligned(4))); /* what is being written */

static struct png_file png; /* what unpacks the pages is the same as for pictures */
#define WITH_PNG

/* That is why it can't be made. What the storage did not give says nothing about the book: step() begins once more */
static int fail(int what)
{
	if (!job.why && !failed)
		job.why = (uint8_t)what;
	return 0;
}

/* ---------- files ---------- */

/* So many bytes from this place, or to it: how many it was */
static uint32_t move(FIL *f, uint32_t at, void *p, uint32_t n, int there)
{
	UINT done = 0;
	if (failed)
		return 0;
	FRESULT r = f_lseek(f, at);
	if (r == FR_OK)
		r = there ? f_write(f, p, n, &done) : f_read(f, p, n, &done);
	wdt_feed();
	if (there && done < n && (r == FR_OK || r == FR_DENIED))
		return (uint32_t)fail(NO_ROOM);
	failed |= r != FR_OK;
	return done;
}

static uint32_t get(uint32_t at, void *to, uint32_t n) { return move(&epub, at, to, n, 0); }

/* What is in `out` goes to the file. It stays there as well, if it is less than all: so whole sectors are written the next time */
static void put_out(FIL *f)
{
	move(f, job.out_at, out, job.out, 1);
	if (job.out == sizeof(out)) {
		job.out_at += job.out;
		job.out = 0;
	}
}

/* The next n bytes of what is written */
static void put_to(FIL *f, const void *p, uint32_t n)
{
	for (const uint8_t *s = p; n;) {
		uint32_t k = sizeof(out) - job.out < n ? sizeof(out) - job.out : n;
		memcpy(out + job.out, s, k);
		s += k;
		n -= k;
		if ((job.out += k) == sizeof(out))
			put_out(f);
	}
}

/* The file goes on at an earlier place */
static void back_to(FIL *f, uint32_t at)
{
	if (at < job.out_at) {
		job.out_at = at & ~511u;
		move(f, job.out_at, out, at & 511, 0);
	}
	job.out = at - job.out_at;
}

/* ---------- the draft ---------- */

static void put(const void *p, uint32_t n)
{
	put_to(&draft, p, n);
	job.draft_at += n;
}

static void put_piece(int kind, int level, uint32_t sum, const char *before, const char *s, const char *end)
{
	uint32_t n = strlen(before), all = n + (uint32_t)(end - s);
	job.entries += kind == 'C';
	job.titles += kind == 'h';
	struct piece p = { (uint8_t)kind, (uint8_t)level, (uint16_t)all, sum };
	put(&p, sizeof(p));
	put(before, n);
	put(s, all - n);
	put("\0\0\0", -all & 3);
}

static void put_name(int kind, int level, uint32_t sum) { put_piece(kind, level, sum, "", "", ""); }

/* So many bytes of it, wherever they are */
static uint32_t get_draft(uint32_t at, void *to, uint32_t n)
{
	uint32_t there = job.stage > PAGE_READ || at + n <= job.out_at ? n : at < job.out_at ? job.out_at - at : 0; /* the end of it may still be in `out` */
	if (there && move(&draft, at, to, there, 0) < there)
		failed = 1;
	if (there < n)
		memcpy((uint8_t *)to + there, out + (at + there - job.out_at), n - there);
	return failed ? 0 : n;
}

/* The piece at this place, if the view has all of it */
static ALWAYS const struct piece *in_view(const struct sight *v, uint32_t at)
{
	uint32_t o = at - v->at;
	const struct piece *p;
	if (at < v->at || o + sizeof(*p) > v->have)
		return 0;
	p = (const void *)(v->in + o);
	return o + sizeof(*p) + p->bytes > v->have ? 0 : p;
}

/* The piece at this place, whole. It stays until the next call with the same view. One that can't be read is as an entry without a title */
static const struct piece *piece(struct sight *v, uint32_t at)
{
	static const struct piece none = { .bytes = SUM_BYTES, .text = { [SUM_BYTES - 1] = 0 } };
	const struct piece *p = in_view(v, at);
	if (p)
		return p;
	v->at = at & ~511u;
	uint32_t k = job.draft_at - v->at < VIEW ? job.draft_at - v->at : VIEW;
	v->have = get_draft(v->at, v->in, k);
	p = in_view(v, at);
	failed |= !p;
	return p ? p : &none;
}

static ALWAYS uint32_t after(uint32_t at, const struct piece *p) { return at + (uint32_t)sizeof(*p) + ((p->bytes + 3u) & ~3u); }

#include "epub_names.h"

/* ---------- letters ---------- */

/* Of what g_letter() returns */
static int is_letter(uint32_t c) { return is_digit((int)c) || c - 'A' < 26 || c - 0x7f < 14 || c == 0xdf || (c >= 0xc0 && c - 0x2000 >= 0x1040 && c < 0xfd00); }

/* Where this letter is next, or 0 */
static const char *next_of(const char *s, int c, const char *end)
{
	while (s < end)
		if (*s++ == c)
			return s - 1;
	return 0;
}

/* How many letters there are from s to end */
static uint32_t letters_in(const char *s, const char *end)
{
	uint32_t n = 0;
	for (; s < end; s++)
		if (*s == MARK)
			s += MARK_BYTES - 1;
		else
			n += (signed char)*s >= -64 && *s != MARK_END; /* but not the later bytes of a letter */
	return n;
}

#define SUM 2166136261u /* of nothing */
static uint32_t sum_of(uint32_t h, const char *s, uint32_t n, int fold) /* fold: with small letters for capitals */
{
	for (; n--; s++)
		h = (h ^ (uint8_t)(fold && (unsigned)*s - 'A' < 26 ? *s + 32 : *s)) * 16777619;
	return h;
}
static uint32_t sum_on(uint32_t h, const char *s, int fold) { return sum_of(h, s, strlen(s), fold); }

/* A sum in letters. Returns where they end */
static char *sum_text(char *to, uint32_t sum)
{
	for (int i = 0; i < SUM_BYTES; i++, sum >>= 6)
		*to++ = (char)('0' + (sum & 63));
	return to;
}

#define IN_PART SHARED
#define IN_PART_CONST SHARED_CONST
#include "unpack.h"

static void draft_back(uint32_t at)
{
	back_to(&draft, at);
	job.draft_at = at;
}

static int other;               /* the storage of the book can't be written: the text goes to the other one */
static const char *draft_path(void) { return store_of(file_dir) ^ other ? "1:A02BOOKS.TMP" : "A02BOOKS.TMP"; }
static void draft_goes(void)
{
	f_close(&draft);
	f_unlink(draft_path());
}

#include "epub_mark.h"
#include "epub_papers.h"
#include "epub_page.h"
#include "epub_order.h"
#include "epub_write.h"

#ifndef SIM
extern uint8_t epub_part[], epub_end[], epub_shared[], epub_pages[], epub_last[]; /* link.ld */
__attribute__((noinline)) static int bring(char which, uint8_t *to, uint8_t *end)
{
	static char name[] = "NOCEPUB0APP";
	name[7] = which;
	return load(name, to, (uint32_t)(end - to)) != 0;
}
#endif

/* The part that is needed comes from the storage, if it is not there already. 0 = that failed */
static int part(int which)
{
	if (part_in == which + 1)
		return 1;
#ifdef SIM
	sim_must(!at_work, "a part of the program for EPUB takes the place of one that runs");
#else
	int far = which == PAGES || which == ORDER;
	part_in = 0;
	if (which == ORDER) /* that lies over what the first two share */
		job.shared = 0;
	else if (which != WRITING && !job.shared && !(job.shared = (uint8_t)bring('S', epub_shared, epub_pages)))
		return 0;
	if (!bring((char)('0' + which), which == PAGES ? epub_pages : far ? epub_shared : epub_part, far ? codec_place + CODEC_PLACE : epub_end))
		return 0;
#endif
	part_in = (uint8_t)(which + 1);
	return 1;
}

/* ---------- memory ---------- */

/* While this works no song plays, and what one needs is free. Behind the part of the radio, which may go on, the decoders' place has parts of this
 * program (link.ld). */
#define WINDOW_SLABS (32768 / SLAB)

#ifdef SIM
static uint8_t epub_order_end[3 * SLAB], *const epub_last = epub_order_end + sizeof(epub_order_end); /* as many as there: link.ld */
#else
extern uint8_t epub_order_end[];
#endif

/* All that nobody else needs just now, in slabs: how many */
static uint32_t slabs_to(uint8_t **to, uint32_t most)
{
	static uint8_t own[4 * SLAB] __attribute__((aligned(4)));
	struct spare s[SPARE_MOST + 5], *last;
	uint32_t n = 0;
	if (song_file.obj.fs || tape_on)
		return 0;
	last = all_spare(s) - 1;
	*last++ = (struct spare){ own, sizeof(own) };
	/* this comes when the pages are done, and their part of the program is gone */
	*last++ = (struct spare){ epub_order_end, (uint32_t)((uintptr_t)epub_last - (uintptr_t)epub_order_end) };
	*last++ = (struct spare){ on_air ? 0 : codec_place, RADIO_PLACE };
	last->at = 0;
	for (struct spare *p = s; p->at; p++)
		for (uint32_t at = -(uint32_t)(size_t)p->at & 3; at + SLAB <= p->bytes && n < most; at += SLAB)
			to[n++] = p->at + at;
	song.failed = SIGN;
	job.memory = around_it();
	return n;
}

static int find_window(void)
{
	WITH_PNG
	uint32_t n = slabs_to(png.slab, WINDOW_SLABS);
	png.store = n * SLAB;
	png.t = &m.tables;
	png.fast = m.fast;
	return n == WINDOW_SLABS || fail(TAPE);
}

static int find_rooms(void)
{
	memset(&m.o, 0, sizeof(m.o));
	m.near.have = m.far.have = 0;
	uint32_t n = slabs_to(m.o.room, ROOMS);
	if (n < WINDOW_SLABS)
		return fail(TAPE);
	order_begins(n);
	return 1;
}

/* ---------- one step after the other ---------- */

/* m.base = the path of this file in the archive, which is in the draft */
static void path_of(const struct page_at *f)
{
	m.near.have = 0; /* the tables of the file before lay there */
	const struct piece *p = piece(&m.near, f->piece);
	uint32_t n = p->bytes < sizeof(m.base) ? p->bytes : sizeof(m.base) - 1;
	memcpy(m.base, p->text, n);
	m.base[n] = 0;
}

/* All papers have been read, and what comes behind them is in the draft from now on */
static void pages_begin(void)
{
	job.pieces_at = job.draft_at;
	job.nth = 0;
	job.stage = PAGE_BEGINS;
}

static int list_of_contents(int which)
{
	if (!job.contents[which].file.at)
		return 0;
	path_of(&job.contents[which]);
	job.stage = which ? OLD_LIST : NEW_LIST;
	return paper_opens(&job.contents[which].file);
}

static void then(int stage, int is_done)
{
	if (is_done)
		job.stage = (uint8_t)stage;
}

/* The papers say which files the book is made of, and in which order */
static void read_papers(void)
{
	switch (job.stage) {
	case MEMORY: /* it begins, or begins again */
		then(LIST, find_window());
		break;
	case LIST:
		if (find_list()) {
			list_again();
			job.stage = PAPER;
		}
		break;
	case PAPER:
		if (find_papers(0)) {
			m.base[0] = 0;
			job.stage = FIRST;
			if (job.spare.at)
				paper_opens(&job.spare);
		}
		break;
	case FIRST:
		if (job.spare.at && file_goes_on())
			break;
		list_again();
		job.spare.at = 0;
		job.stage = MAIN;
		break;
	case MAIN:
		if (find_papers(1)) {
			job.stage = job.locks.at ? LOCKS : PACKAGE;
			paper_opens(job.locks.at ? &job.locks : &job.main);
		}
		break;
	case LOCKS:
		if (!file_goes_on()) {
			paper_opens(&job.main);
			job.stage = PACKAGE;
		}
		break;
	case PACKAGE:
		if (!file_goes_on()) {
			job.at = 0;
			m.near.have = 0; /* its tables lay there */
			job.stage = FIND;
		}
		break;
	case FIND:
		then(FILES, find_pages());
		break;
	case FILES:
		if (find_files()) {
			job.lists_at = job.draft_at;
			if (!list_of_contents(0) && !list_of_contents(1))
				pages_begin();
		}
		break;
	default: /* NEW_LIST, OLD_LIST */
		if (!file_goes_on() && (job.stage == OLD_LIST || job.draft_at > job.lists_at || !list_of_contents(1)))
			pages_begin();
	}
}

/* The next page, as pieces in the draft */
static void read_page(void)
{
	struct page_at f;
	if (job.stage == PAGE_READ) {
		if (file_goes_on())
			return;
		page_ends();
		job.done += job.packed_now;
		job.nth++;
		job.stage = PAGE_BEGINS;
	} else if (job.nth == job.pages || job.over) {
		put_out(&draft);
		job.stage = ROOM;
	} else if (get_draft(job.pages_at + job.nth * sizeof(f), &f, sizeof(f)) < sizeof(f)) {
		return;
	} else if (f.sum == job.contents[0].sum) { /* that is the list of contents, which is known */
		job.nth++;
	} else {
		path_of(&f);
		page_begins();
		job.packed_now = f.file.packed;
		job.stage = PAGE_READ;
		file_begins(&f.file, &of_pages);
	}
}

/* All of them are there: what are the headings, and what goes? Then the text is written */
static void put_in_order(void)
{
	switch (job.stage) {
	case ROOM:
		then(GATHER, find_rooms());
		break;
	case GATHER:
		then(CONTENTS, gather());
		break;
	case CONTENTS:
		then(HEADS, contents());
		break;
	case HEADS:
		if (headings()) {
			names();
			job.stage = OWN_LISTS;
		}
		break;
	case OWN_LISTS:
		then(RANKS, own_lists());
		break;
	case RANKS:
		if (!ranks())
			break;
		if (!m.o.letters)
			fail(PICTURES);
		job.stage = WRITE;
		break;
	default:
		if (!m.o.writes)
			write_begins();
		else if (write_on() && write_ends())
			job.stage = DONE;
	}
}

/* The next piece of the work. Each takes a few thousandths of a second */
static void work(void)
{
	if (job.stage < PAGE_BEGINS)
		read_papers();
	else if (job.stage < ROOM)
		read_page();
	else
		put_in_order();
}

/* ---------- it begins and ends ---------- */

static uint8_t opened;          /* so many of the three files are open */

static void text_path(char *path)
{
	path_join(path, other ? AWAY(file_dir) : file_dir, file_name);
	TEXT_NAME(path);
}

/* whole: the text is complete. Otherwise nothing stays of it. 0 = it is not */
static int close_all(int whole)
{
	char path[BOOK_PATH];
	if (opened > 2) {
		if (f_close(&text) != FR_OK)
			whole = 0;
		text_path(path);
		if (!whole)
			f_unlink(path);
	}
	if (opened > 1)
		draft_goes();
	if (opened)
		f_close(&epub);
	opened = 0;
	return whole;
}

static int opens(FIL *f, const char *path, BYTE how)
{
	FRESULT r = f_open(f, path, how);
	wdt_feed();
	if (r == FR_OK)
		return ++opened;
	if (how & FA_WRITE && (r == FR_DENIED || r == FR_WRITE_PROTECTED))
		return fail(r == FR_DENIED ? NO_ROOM : NO_PLACE);
	failed = 1;
	return 0;
}

/* It begins, or begins once more */
static void begin(void)
{
	char path[BOOK_PATH];
	memset(&job, 0, sizeof(job));
	memset(&paper, 0, sizeof(paper));
	memset(&page, 0, sizeof(page));
	failed = 0;
	if (!on_air) /* parts of this go to where the decoder of the last song is: the next song brings its own again, even if one of them cannot be read */
		codec_lend();
	other = !can_write(store_of(file_dir));
	if (other && !can_write(!store_of(file_dir))) {
		fail(NO_PLACE);
		return;
	}
	path_join(path, file_dir, file_name);
	if (!opens(&epub, path, FA_READ))
		return;
	job.size = (uint32_t)f_size(&epub);
	if (!job.size || f_size(&epub) >> 31) { /* 0 would mean that it has not begun yet */
		fail(f_size(&epub) ? LARGE : DAMAGED);
		return;
	}
	job.sum = book_sum(&epub, out);
	failed = !job.sum;
	if (other)
		f_mkdir(AWAY(file_dir));
	if (!opens(&draft, draft_path(), FA_READ | FA_WRITE | FA_CREATE_ALWAYS))
		return;
	text_path(path);
	if (part(WRITING))
		keep_cover(path);
	opens(&text, path, FA_READ | FA_WRITE | FA_CREATE_ALWAYS);
}

/* The next step: 0 = nothing is left to do */
static int step(void)
{
	if (job.why || job.stage == DONE) {
		if (!close_all(!job.why) && !job.why)
			job.why = UNREAD;
		return 0;
	}
	if (failed) { /* perhaps it was only a moment: all of it once more */
		close_all(0);
		if (++tries < 4)
			begin();
		else
			job.why = UNREAD;
	} else if (job.stage && (song.failed != SIGN || job.memory != around_it())) { /* somebody has taken the memory */
		fail(TAPE);
	} else if (!part(job.stage < PAGE_BEGINS ? PAPERS : job.stage < ROOM ? PAGES : job.stage < WRITE ? ORDER : WRITING)) {
		failed = 1;
	} else {
		work();
	}
	return 1;
}

/* ---------- on the screen ---------- */

#include "solid.h"

#define SOLID_Y 54
#define SOLID_R 27
#define NAME_Y 90
#define WORDS_Y 107
#define LINE_Y 129
#define LINE_W 106
#define EACH 80                 /* ms from one picture of the solid to the next: they take a tenth of the time */

static uint8_t hushed;          /* the song waits */
static uint32_t drawn_t, hushed_t;
static int line_w, runs, scrolled; /* the name has no room, and moves */

/* How much is done, of LINE_W. Three quarters of the time go into the pages, and an eighth into writing the text */
static int so_far(void)
{
	uint32_t from = 0, to = 48, a = job.done, b = job.packed;
	if (job.stage == PAGE_READ)
		a += job.packed_now - png.way.left;
	if (job.stage > ROOM) {
		from = job.stage < CONTENTS ? 48 : job.stage < WRITE ? 52 : 56;
		to = from < 56 ? from + 4 : 64;
		a = m.o.at;
		b = job.draft_at;
	}
	return job.stage < PAGE_BEGINS ? 1 : (int)((from * 64 + (to - from) * (a < b ? a / (b / 64 + 1) : 64)) * LINE_W >> 12);
}

static void scene(void)
{
	static const char *const why[][2] = {
		{ "Can't read it", "Copy it once more" }, { "Locked", "Only the shop's own app can open it" }, { "No room" }, { "No room" },
		{ "Can't read it", "Open it once more" }, { "Too large", "Make it ready on the computer first" },
		{ "No room for it", "Not while something is recorded" }, { "Only pictures", "There is no text in this book" }
	};
	char s[TR_ROOM];
	g_grad(T->bg, T->bg2);
	ui_status("Books", T->dim);
	if (job.why) {
		ui_page(50, &i_book, why[job.why - 1][0], job.why == NO_ROOM || job.why == NO_PLACE ? no_save(own_file("")) : why[job.why - 1][1]);
		return;
	}
	solid(TESSERACT, 64 * 16, SOLID_Y * 16, SOLID_R * 16, (int)(drawn_t * 9), (int)(drawn_t * 5), 0, 16);
	book_name(s, sizeof(s), file_name);
	runs = ui_middle(NAME_Y, &f_bold, s, T->text, 1);
	ui_center(WORDS_Y, &f_body, hushed ? "The music waits" : "Getting ready", T->dim);
	g_rect((LCD_W - LINE_W) / 2, LINE_Y, LINE_W, 2, T->line);
	g_rect((LCD_W - LINE_W) / 2, LINE_Y, line_w, 2, T->accent);
	ui_button(3, KEY_Y, &k_back, "Stop");
}

/* The book is ready, or nobody wants it any more. 1 = in a moment: the song goes on first */
static int goes(void)
{
	close_all(0);
	if (!hushed)
		return 0;
	hushed = 0;
	if (cut_song || ringing) /* it stood still, or there is an alarm: whoever likes to goes on with it at Home (app.h) */
		cut_song = 1;
	else if (!song_file.obj.fs)
		app_song(1);
	key_inject = KEY_BACK;
	return 1;
}

static int open(void)
{
	app_busy = 1;
	if (song_file.obj.fs && !tape_on) {
		cut_song = np_paused;
		hushed = 1;
		hushed_t = clock_ms();
		app_song(0);
	}
	return 1;
}

static void close(void) { goes(); }

static int button(int k) { return k != KEY_BACK || goes(); }

static void tick(void)
{
	uint32_t t = clock_ms(), t0 = cycles();
	int r;
	if (song_file.obj.fs && !tape_on) {
		if (!hushed || t - hushed_t > 3000) { /* a button on the headphones has begun one: that goes first */
			close_all(0);
			hushed = 0;
			app_busy = APP_OVER;
		}
		return;
	}
	if (!job.size && !job.why) {
		if (tape_on)
			fail(TAPE);
		else
			begin();
	}
	do /* one in any case: a storage that fails may take longer than that to say so */
		r = step();
	while (r && cycles() - t0 < 24 * 96000);
	if (!r && !job.why) {
		app_next = (uint16_t)(app_next << 8 | (APP_BOOKS + 1)); /* that comes next, and then what was to come */
		if (!goes())
			app_busy = APP_OVER;
		return;
	}
	if (!r && app_busy) {
		app_busy = 0;
		app_draw(0, LCD_H);
	}
	if (r && t - drawn_t > EACH) {
		drawn_t = t;
		app_draw(SOLID_Y - SOLID_R - 4, 2 * SOLID_R + 8); /* a corner has its light around it */
		if (line_w != so_far()) {
			line_w = so_far();
			app_draw(LINE_Y, 2);
		}
		if (runs && scrolled != ui_scroll) {
			scrolled = ui_scroll;
			app_draw(NAME_Y, f_bold.height);
		}
	}
}

APP_HEAD app_epub = { APP_MAGIC, open, scene, button, tick, close, 0, 0, 0 };
