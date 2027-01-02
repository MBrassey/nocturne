/* Makes the cover of an EPUB, for the shelf of Books (bookshelf.c): finds its picture in the archive, and makes it as wide as the display, in the
 * same blocks as tools/cover.py. They go behind the text that was made of the book (epub.h). If nobody has opened that yet, they go into a file of
 * their own, behind what the book is called and who has written it: the name of an EPUB often does not say that.
 *
 * Which picture it is follows cover_of() in tools/book.py: whoever changes one looks at the other.
 *
 * All this lies in the decoders' place, and it borrows the rest of their memory: so nothing may be heard meanwhile (bookcover.h). Behind the variables two
 * parts take turns: what makes the cover from a JPEG (bookcover_jpeg.h), and from a PNG (bookcover_png.h). The work is done a little at a time. Until
 * the cover is ready nothing of it is written but a draft, and that belongs to whoever calls. docs/dev/books.md tells more. */
#include <string.h>
#include "bookcover.h"
#include "bits.h"
#include "blocks.h"
#include "epub.h"
#include "gfx.h"
#include "hw.h"
#include "lcd.h"
#include "library.h"
#include "load.h"
#include "player.h"

enum { JPEG, PNG, OTHER };        /* the parts, and the pictures that they are for */
#ifdef SIM
void sim_work(unsigned us); /* what takes the player time takes the simulator's clock some, too */
void sim_must(int ok, const char *what);
static uint8_t bookcover_part[1], __bookcover_part_most[1];
#define SPENT(cycles) sim_work((unsigned)(cycles) / 96)
#define HERE(which) sim_must(part_in == which + 1, "a part of what makes covers of books that is not there")
#define PART_CODE(which)
#define PART_TABLE(which)
#define PART_VARS(which)
#define PART_ENTRY(which) __attribute__((noinline))
#else
extern uint8_t bookcover_part[], __bookcover_part_most[]; /* link.ld */
#define SPENT(cycles) (void)0
#define HERE(which) (void)0
#define PART_CODE(which) __attribute__((section(".bookcover_" #which)))
#define PART_TABLE(which) __attribute__((section(".bookcover_" #which "_const")))
#define PART_VARS(which) __attribute__((section(".bookcover_" #which "_vars")))
#define PART_ENTRY(which) __attribute__((noinline)) PART_CODE(which) /* others call it */
#endif
#define ALWAYS inline __attribute__((always_inline))

/* ---------- what is going on ---------- */

/* Where the cover may be. BOX tells which file is the main paper of the book. That says it for SURE, or by a name: then it is read AGAIN if it had
 * not said yet what has that name. Or there is a page for it, the GUIDE. Or a picture is only CALLED like a cover; and some books say nothing at all,
 * and have it on their FIRST page. The first picture that is there ends it, and what has no path is left out */
enum { BOX, MAIN, SURE, AGAIN, NAMED, GUIDE, ON_GUIDE, CALLED, FIRST, ON_FIRST, WAYS };
#define PICTURES (1 << SURE | 1 << NAMED | 1 << ON_GUIDE | 1 << CALLED | 1 << ON_FIRST)
#define PAGES (1 << GUIDE | 1 << FIRST)
/* The archive's list of files is looked for; a file in it; a paper or a page is read. A picture is unpacked to the draft; its part makes the cover of it.
 * What there is then, or that there is none, is written down */
enum { LIST, SEEK, READ, UNPACK, PICTURE, WRITE };

#define PATH 224                  /* bytes of a name in the archive: a longer one is not found; */
#define TITLE 192                 /* and here what is longer is cut off: */
#define AUTHOR 96                 /* both together are shorter than a row of blocks (epub.h) */
#define WIDE (LCD_W / 4)          /* blocks */
#define MOST_ROWS (LCD_H / 4)     /* of blocks: what is longer is cut below, where the words stand */
#define FEW_ROWS 8                /* a line is no cover, */
#define FEW_LETTERS 200           /* and a page with more of them is one with a picture in the text */
#define MOST_BYTES (12u << 20)    /* of a picture, unpacked; */
#define SLICE (10 * CYCLES_PER_MS) /* of work at a time */

static struct {
	uint8_t stage;
	int8_t what;
	uint8_t in_head;              /* of a page: between <head> and </head> */
	uint32_t size, sum;           /* of the book (epub.h) */
	uint32_t files, list, before; /* in the archive: so many; where the list of them is; bytes before all of it */
	uint32_t at, nth;             /* so far has that been looked through */
	uint32_t named, first;        /* sums of the names that the cover and the first page have among the files of the book */
	uint32_t letters;             /* so many are on this page */
	uint32_t n, written;          /* bytes of the picture that wait for the draft, and that it has */
	struct block *block, *late;   /* the cover is made there (a PNG has another place); */
	int rows, early;              /* so many rows of blocks. From number `early` on they wait in `late` */
} job;
static uint8_t failed;            /* the storage did not answer, or it is full */
static uint8_t part_in;           /* this part is there, + 1 */

/* ---------- memory ---------- */

/* No controller reaches the first of these: nothing goes straight from a storage to there. The second has, together with more_buf, the 32 KB before
 * what is being unpacked; and once that is over, what a JPEG needs. In the third is what has come from a storage, and what goes to the draft; or later the
 * rows of pixels: six that are being made, and two before them (squeeze.h) */
#define OURS static
#define CHUNK 512
#define SCANS 10
#define j (COVER->jpeg)
#include "jpeg.h"
#define NEAR 9
#include "png.h"
struct papers {
	struct png_file unpacked;
	char path[WAYS][PATH];
	char title[TITLE], author[AUTHOR];
	char value[PATH], to[PATH], now[2 * AUTHOR > TITLE ? 2 * AUTHOR : TITLE]; /* of an attribute; where that leads; the words of an element */
	struct tables tables;
	uint16_t fast[1 << NEAR];
	uint8_t length[LENGTHS], in[SLAB];
};
#define PAPERS ((struct papers *)(void *)codec_more)
#define UNIT_ROWS 4
#define AHEAD 2
struct cover { uint8_t tables[1020]; struct block block[MOST_ROWS * WIDE]; struct jpeg jpeg; };
#define COVER ((struct cover *)(void *)codec_mem)
#define DATA 4096
static uint8_t *const came = song_in, *const goes = song_in + DATA;
static uint32_t *const rows = (uint32_t *)(void *)(song_in + DATA);
_Static_assert(sizeof(struct papers) <= CODEC_MORE && sizeof(struct cover) <= CODEC_MEM && 2 * DATA <= INBUF, "room");
_Static_assert((2 + UNIT_ROWS + AHEAD) * LCD_W * sizeof(*rows) <= DATA, "room for the rows of pixels");
_Static_assert(CODEC_MEM / SLAB + (MORE_BUF + sizeof(song_wide)) / SLAB >= WINDOW / SLAB, "room for what is unpacked");
_Static_assert(TITLE + AUTHOR + 8 < WIDE * sizeof(struct block), "what tells() writes before a cover is no row of it");

/* ---------- files ---------- */

static FIL beside, book, *draft;  /* beside the book: what has its text, and this */
static FIL *from;                 /* that one is read: */
static uint32_t origin, limit;    /* from there on, up to there; */
static uint8_t pieces;            /* in one piece at a time, or in four from different places, each with the number */
static uint32_t held[4];          /* that it has in the file, + 1 */

#define ORIGIN origin
#define RARE 1
#define PRINTING 1
static uint8_t exif_o;
static const struct scan *cur;

static void reads(FIL *f, uint32_t at, uint32_t end)
{
	from = f;
	origin = at;
	limit = end;
	pieces = 1;
	memset(held, 0, sizeof(held));
}

/* n bytes of it, or fewer at its end */
static UINT get(uint32_t at, void *to, UINT n)
{
	uint32_t size = DATA / pieces;
	UINT got = 0, k, br;
	for (at += origin; got < n && at < limit; got += k, at += k) {
		uint32_t number = at / size, past = at % size, i = pieces > 1 ? (uint32_t)(cur - j.scan) % pieces : 0;
		uint8_t *d = came + i * size;
		if (held[i] != number + 1) {
			held[i] = 0;
			if (f_lseek(from, number * size) != FR_OK || f_read(from, d, size, &br) != FR_OK) {
				failed = 1;
				break;
			}
			wdt_feed();
			held[i] = number + 1;
		}
		k = size - past < n - got ? size - past : n - got;
		k = k < limit - at ? k : limit - at;
		memcpy((uint8_t *)to + got, d + past, k);
	}
	return got;
}

/* ---------- where it may be ---------- */

/* By its first 8 bytes */
static int kind_of(const uint8_t *p)
{
	return p[0] == 0xff && p[1] == 0xd8 && p[2] == 0xff ? JPEG : !memcmp(p, "\x89PNG\r\n\x1a\n", 8) ? PNG : OTHER;
}

/* On to the next place. None is left: then it is known that the book has none */
static void next(void)
{
	do
		job.what++;
	while (job.what < WAYS && !*PAPERS->path[job.what]);
	job.stage = job.what < WAYS ? SEEK : WRITE;
	job.at = job.list;
	job.nth = job.letters = job.in_head = 0;
	job.written = job.n = 0;
	job.rows = 0;
	reads(&book, 0, job.size);
}

/* ---------- the papers, and the pages ---------- */

/* What unpacks and reads them is the same as in the converter (epubapp.c). A file that can't be read is as good as none */
#define m (*PAPERS)
#define ALSO(which) /* all of it is there */
#define SHARED
#define SHARED_CONST
#define SHARED_HERE() (void)0
#define WITH_PNG
#define IN_PART
#define IN_PART_CONST
#define fail(why) 0
#define png PAPERS->unpacked
#define PIECES (job.stage == PICTURE) /* or it is that of the archive */
struct member { uint32_t at, packed; }; /* a file in the archive: where its head is, and how many bytes of it follow */
#include "epub_names.h"
#include "unpack.h"
#include "epub_mark.h"
#include "epub_zip.h"
#undef ALSO

/* Behind the archive's list of files there is a mark, and then at most 64 KB */
static void find_list(void)
{
	uint8_t b[ZIP_WIDE + ZIP_END];
	for (int i = 0; i < 256; i++, job.at++) {
		if (job.at > 65535 || job.at + ZIP_END > job.size) { /* this is no archive */
			job.stage = WRITE;
			return;
		}
		uint32_t at = job.size - ZIP_END - job.at, before = at < ZIP_WIDE ? at : ZIP_WIDE;
		if (get(at - before, b + ZIP_WIDE - before, before + ZIP_END) < before + ZIP_END || !list_from(b + ZIP_WIDE, at))
			continue;
		next();
		return;
	}
}

static struct {             /* the element that begins, as its attributes tell it */
	uint8_t picture, sure, called; /* a file: one that is drawn; the cover; its name looks like that */
	uint8_t aside;          /* linear="no" */
	uint8_t cover;          /* it says what the cover is */
	uint8_t helper;         /* this person is not the author, but has translated it or the like */
	uint32_t id;            /* the sum of its name, or of the one that it tells */
	uint16_t n;             /* so many bytes of words are in m.now since it has begun */
} paper;

/* One that is called like this is likely to be the cover: cover.jpg */
static int like_a_cover(const char *s)
{
	static const char words[] = "cover\0couverture\0portada\0copertina\0omslag\0ok\u0142adka\0\u043e\u0431\u043b\u043e\u0436\u043a\u0430\0";
	for (const char *w = words; *w; w += strlen(w) + 1)
		for (const char *p = s; *p; p++) {
			size_t k = 0;
			while (w[k] && (p[k] == w[k] || ((unsigned)p[k] - 'A' < 26 && p[k] + 32 == w[k])))
				k++;
			if (!w[k])
				return 1;
		}
	return 0;
}

/* The place where this element leads may have the cover. The first one counts */
static void leads(int what)
{
	if (!*m.path[what])
		strcpy(m.path[what], m.to);
}

/* An attribute; or without a name: the element is new */
static void key(void)
{
	const char *k = mark.key, *colon = strrchr(k, ':');
	char *v = m.value;
	if (!*k) {
		memset(&paper, 0, sizeof(paper));
		*m.to = 0;
		return;
	}
	k = colon ? colon + 1 : k;
	if (is(k, "href") || is(k, "src") || is(k, "full-path")) {
		char *part = strchr(v, '#');
		if (part)
			*part = 0;
		plain_path(v);
		inside(job.what == BOX ? "" : m.path[job.what], v);
		paper.called |= like_a_cover(path_name(v));
	} else if (is(k, "id") || is(k, "idref") || is(k, "content")) {
		paper.id = name_sum(v, 32);
		paper.called |= is(k, "id") && like_a_cover(v);
	} else if (is(k, "media-type")) {
		paper.picture = find_in(v, "image/") && !find_in(v, "svg");
	} else if (is(k, "properties")) {
		paper.sure = find_in(v, "cover-image") != 0;
	} else if (is(k, "linear")) {
		paper.aside = (uint8_t)same_name(v, "no");
	} else if (is(k, "name") || is(k, "type")) {
		paper.cover = (uint8_t)same_name(v, "cover");
	} else if (is(k, "role")) {
		paper.helper = !is(v, "aut");
	}
}

/* A file of the book: a picture that may be the cover, or the first page */
static void an_item(void)
{
	if (paper.picture && paper.sure)
		leads(SURE);
	if (paper.picture && job.named && (paper.id == job.named || name_sum(m.to, 32) == job.named))
		leads(NAMED);
	if (paper.picture && paper.called)
		leads(CALLED);
	if (job.first && paper.id == job.first)
		leads(FIRST);
}

static void begins(void)
{
	const char *name = mark.name;
	paper.n = 0;
	if (PAGES >> job.what & 1) {
		job.in_head |= is(name, "head");
		if ((is(name, "img") || is(name, "image")) && *m.to)
			leads(job.what + 1);
	} else if (is(name, "item")) {
		an_item();
	} else if (is(name, "itemref")) {
		if (!job.first && !paper.aside)
			job.first = paper.id;
	} else if (is(name, "meta")) {
		if (paper.cover)
			job.named = paper.id;
	} else if (is(name, "reference")) {
		if (paper.cover)
			leads(GUIDE);
	} else if (is(name, "rootfile") && *m.path[MAIN] == '.') { /* so it is known, and not any that is called like one */
		strcpy(m.path[MAIN], m.to);
	}
}

static void ends(void)
{
	if (is(mark.name, "head"))
		job.in_head = 0;
	if (job.what != MAIN || !paper.n)
		return;
	uint32_t n = paper.n, k = strlen(m.author), apart = k ? 2 : 0;
	while (n && strchr(" :*-,;", m.now[n - 1]))
		n--;
	if (is(mark.name, "title") && !*m.title) {
		memcpy(m.title, m.now, n);
	} else if (is(mark.name, "creator") && !paper.helper && k + apart + (n = person(m.now, n)) < AUTHOR) {
		memcpy(m.author + k, ", ", apart);
		memcpy(m.author + k + apart, m.now, n); /* there are only zeros behind it */
	}
}

/* A letter between marks */
static void says(uint32_t c)
{
	if (PAGES >> job.what & 1)
		job.letters += !job.in_head && !is_blank(c) && c != 0xa0;
	else
		paper.n = and_this(m.now, paper.n, is(mark.name, "creator") ? AUTHOR - 1 : TITLE - 1, c);
}

static const struct listener of_cover = { key, begins, ends, says };

/* ---------- files in the archive ---------- */

/* The place for what is unpacked: 32 KB */
static void finds_window(void)
{
	const struct { uint8_t *at; uint32_t bytes; } room[] = { { (uint8_t *)codec_mem, CODEC_MEM }, { more_buf, MORE_BUF + sizeof(song_wide) } };
	uint32_t n = 0;
	for (int i = 0; i < 2; i++)
		for (uint32_t k = 0; k + SLAB <= room[i].bytes && n < WINDOW / SLAB; k += SLAB)
			png.slab[n++] = room[i].at + k;
	png.store = WINDOW;
	png.t = &m.tables;
	png.fast = m.fast;
}

/* The part that makes a cover from such a picture. 0 = it cannot be read, or something has failed before */
static int part(int which)
{
	static char name[] = "NOCBCOV0COD";
	if (part_in == which + 1)
		return 1;
	name[7] = (char)('0' + which);
	failed |= !load(name, bookcover_part, (uint32_t)(uintptr_t)__bookcover_part_most);
	part_in = (uint8_t)(failed ? 0 : which + 1);
	return !failed;
}

PART_ENTRY(JPEG) static void jpeg_begins(void);
PART_ENTRY(PNG) static void png_begins(void);

/* No cover can be made of this picture. What may be found elsewhere is not the cover then */
static void no_good(void)
{
	job.what = WAYS - 1;
	next();
}

/* The picture is in this file, from there on and up to there. Its part may have the place of the 32 KB for itself */
static void begin_picture(FIL *f, uint32_t at, uint32_t end)
{
	uint8_t b[8] = { 0 };
	reads(f, at, end);
	get(0, b, sizeof(b));
	int kind = kind_of(b);
	if (kind == OTHER) {
		no_good();
	} else if (part(kind)) {
		job.stage = PICTURE;
		kind == PNG ? png_begins() : jpeg_begins();
	}
}

/* This one is looked for: it begins. A picture that is not packed can be read where it is */
static void begin_file(const struct member *f)
{
	int is_picture = PICTURES >> job.what & 1;
	if (!file_begins(f, &of_cover)) {
		next();
		return;
	}
	job.stage = is_picture ? UNPACK : READ;
	if (is_picture && png.way.state == AS_IS) {
		uint32_t at = png.way.pos, left = at < job.size ? job.size - at : 0;
		begin_picture(&book, at, at + (f->packed < left ? f->packed : left));
	} else if (is_picture && f_lseek(draft, 0) != FR_OK) {
		failed = 1;
	}
}

/* Is one of the next files of the list the one that is looked for? A path that begins with a dot is only the end of a name */
static void find_file(void)
{
	uint8_t h[ZIP_ENTRY], more[ZIP_MORE + ZIP_OVER] = { 0 };
	char *name = m.value, *path = m.path[job.what];
	for (int i = 0; i < 16; i++) {
		if (job.nth++ >= job.files || get(job.at, h, ZIP_ENTRY) < ZIP_ENTRY || le32(h) != TEXT4('P', 'K', 1, 2)) {
			if (job.what == MAIN && *path != '.') { /* what should name it is wrong */
				strcpy(path, ".opf");
				job.what--;
			}
			next();
			return;
		}
		uint32_t n = le16(h + 28), at = job.at + ZIP_ENTRY + n, bytes = le16(h + 30), k = get(job.at + ZIP_ENTRY, name, n < PATH ? n : PATH - 1);
		name[k] = 0;
		job.at = at + bytes + le16(h + 32);
		if (!same_name(*path == '.' && k > 4 ? name + k - 4 : name, path))
			continue;
		strcpy(path, name);
		struct member f = file_from(h, more, get(at, more, bytes < ZIP_MORE ? bytes : ZIP_MORE));
		begin_file(&f);
		return;
	}
}

/* Some more of a paper or a page */
static void read_on(void)
{
	char *here = m.path[job.what], *behind = m.path[job.what + 1];
	int goes_on = file_goes_on();
	if (PAGES >> job.what & 1 && png.seen && png.seen <= SLAB && kind_of(png.slab[0]) != OTHER) { /* instead of a page there is the picture itself */
		strcpy(behind, here);
		goes_on = 0;
	} else if (job.letters >= FEW_LETTERS) {
		*behind = 0;
		goes_on = 0;
	}
	if (goes_on)
		return;
	if (job.what == MAIN && !*m.path[NAMED])
		strcpy(m.path[AGAIN], here);
	next();
}

/* It is packed, as most of them are, and has to be read here and there: so it goes to the draft */
static void put_draft(void)
{
	UINT done;
	failed |= f_write(draft, goes, job.n, &done) != FR_OK || done < job.n;
	job.written += job.n;
	job.n = 0;
	wdt_feed();
}

static void unpack_on(void)
{
	const uint8_t *p = 0;
	int n = file_more(&p);
	if (n < 0) {
		put_draft();
		begin_picture(draft, 0, job.written);
		return;
	}
	memcpy(goes + job.n, p, (size_t)n);
	job.n += (uint32_t)n;
	if (job.n == DATA) /* no piece goes beyond the end of a sector: it always gets there */
		put_draft();
	if (job.written > MOST_BYTES)
		next();
}
#undef m

/* ---------- the picture ---------- */

static const struct { int w; } now = { LCD_W };
#define ACROSS LCD_W
#define ACC (rows + 2 * LCD_W)
#define ROWS_PART PART_CODE(JPEG)
#include "jpeg_rows.h"
#include "squeeze.h"

/* A row of blocks is complete */
static void seal(void)
{
	if (unit >= 0) {
		struct block *to = unit < job.early ? job.block + unit * WIDE : job.late + (unit - job.early) * WIDE;
		if (!unit) /* above the picture is what lies at its edge, */
			memcpy(rows, rows + LCD_W, LCD_W * 4);
		if (unit + 1 == job.rows) /* and below it */
			memcpy(rows + 5 * LCD_W, rows + 4 * LCD_W, LCD_W * 4);
		for (int x = 0; x < LCD_W; x += 4) {
			float px[16][3];
			for (int i = 0; i < 16; i++)
				sharp(rows + (1 + (i >> 2)) * LCD_W + x + (i & 3), x + (i & 3), LCD_W, px[i]);
			squeeze((const float (*)[3])px, to++);
		}
	}
	memcpy(rows, rows + 4 * LCD_W, LCD_W * 4 * (2 + AHEAD));
	unit++;
	fresh = lost = 1;
}

#include "bookcover_jpeg.h"
#include "bookcover_png.h"

/* ---------- what stays ---------- */

static char *put_text(char *to, const char *s)
{
	strcpy(to, s);
	return to + strlen(to);
}

/* What the book is called and who has written it, as its text will begin. Returns how many bytes that are */
static uint32_t tells(char *to)
{
	char *s = to;
	if (*PAPERS->title)
		s = put_text(put_text(put_text(s, "# "), PAPERS->title), "\n");
	if (s > to && *PAPERS->author)
		s = put_text(put_text(put_text(s, "#### "), PAPERS->author), "\n");
	return (uint32_t)(s - to);
}

/* Opens what lies beside the book, if that has its text: how long it is, and its end goes to `is`. Otherwise it becomes a new file: 0 */
static uint32_t made_open(const char *made, struct made_from *is)
{
	UINT done;
	if (f_open(&beside, made, FA_READ | FA_WRITE) == FR_OK) {
		FSIZE_t size = f_size(&beside);
		if (size > sizeof(*is) && f_lseek(&beside, size - sizeof(*is)) == FR_OK && f_read(&beside, is, sizeof(*is), &done) == FR_OK &&
			!memcmp(is->mark, MADE_MARK, sizeof(is->mark)) && is->size == job.size && is->sum == job.sum && is->length)
			return (uint32_t)size;
		f_close(&beside);
	}
	*is = (struct made_from){ MADE_MARK, job.size, job.sum, 0 };
	failed |= f_open(&beside, made, FA_WRITE | FA_CREATE_ALWAYS) != FR_OK;
	return 0;
}

/* The cover goes behind what is there, and so that all of it is written in one go: first comes what its last sector has already. Until the file is
 * closed its folder says that it is as long as before. 0 = that failed, and nothing has changed */
static int put(const char *path, int away)
{
	struct made_from is;
	char *made = strcpy((char *)came, path); /* nothing is read from the book any more */
	if (away)
		path_join(made, AWAY(path), strrchr(path, '/') + 1);
	TEXT_NAME(made);
	uint8_t *all = (uint8_t *)codec_mem; /* what a JPEG has before its blocks is not needed any more: there is room for old and for what tells() says */
	uint32_t end = made_open(made, &is), old = end % SLAB, n = end ? old : tells((char *)all), bytes = (uint32_t)job.rows * WIDE * sizeof(struct block);
	UINT done = 0;
	if (failed)
		return 0;
	memmove(all + n, job.block, bytes);
	memcpy(all + n + bytes, &is, sizeof(is));
	n += bytes + sizeof(is);
	int ok = f_lseek(&beside, end - old) == FR_OK && (!old || (f_read(&beside, all, old, &done) == FR_OK && done == old)) &&
		f_lseek(&beside, end - old) == FR_OK && f_write(&beside, all, n, &done) == FR_OK && done == n;
	if (!ok && f_lseek(&beside, end) == FR_OK)
		f_truncate(&beside);
	ok = f_close(&beside) == FR_OK && ok;
	if (!ok && !end)
		f_unlink(made);
	return ok;
}

/* ---------- the work ---------- */

static int begin(const char *path, FIL *work)
{
#ifdef SIM
	*(uint32_t *)(void *)codec_place = COVER_MAKER;
#endif
	memset(&job, 0, sizeof(job));
	memset(PAPERS, 0, sizeof(*PAPERS));
	finds_window();
	failed = part_in = 0;
	job.what = -1;
	job.block = COVER->block;
	job.early = MOST_ROWS;
	draft = work;
	strcpy(PAPERS->path[BOX], "META-INF/container.xml");
	strcpy(PAPERS->path[MAIN], ".opf");
	if (f_open(&book, path, FA_READ) != FR_OK || f_size(&book) >> 31)
		return 0;
	job.size = (uint32_t)f_size(&book);
	job.sum = book_sum(&book, came);
	reads(&book, 0, job.size);
	return 1;
}

static int on(void)
{
	uint32_t t0 = cycles();
#ifdef SIM
	sim_must(maker() && quiet(), "a cover is made where something plays");
#endif
	while (job.stage != WRITE && !failed && cycles() - t0 < SLICE)
		switch (job.stage) {
		case LIST:
			find_list();
			break;
		case SEEK:
			find_file();
			break;
		case READ:
			read_on();
			break;
		case UNPACK:
			unpack_on();
			break;
		default:
			part_in == PNG + 1 ? png_goes_on() : jpeg_goes_on(t0);
		}
	return failed ? -1 : job.stage == WRITE;
}

BOOKCOVER_HEAD bookcover = { COVER_MAKER, begin, on, put };
