/* Books on the PC without the rest of the system: os/src/books.c itself and the real fonts, on storages made up here.
 *   pages show SIZE FILE...          all pages of each file, for books_test.py. Backwards, from anywhere and after changes of the
 *                                    size they must be the same as forwards, and the drawing must never read
 *   pages letters SIZE FILE          how high the three fonts of this size are, and from line to line; and for each character of a list of numbers: how wide it
 *                                    is in each of them, whether it is a capital letter and which one without accents, how far from a large one the text
 *                                    beside it begins, and what is written for it
 *   pages big FILE...                as show for large files, only here and there
 *   pages slow FILE...               how long it does not answer: when each is opened, for a key, for one that is held (ten pages at a
 *                                    time), and while it looks through the book
 *   pages trouble FILE...            reading fails at each moment while a page is looked for: once it works again all pages are as before
 *   pages crowded FILE               more chapters than the list has room for: it does not change while it is on show
 *   pages names FILE...              the list of chapters, and that of bookmarks with one where each begins and one on the page after that
 *   pages fuzz AMOUNT SEED FILE...   (seconds, or files: 700x) damaged files, any key at any time, storages that fail, go and come
 *   pages places [N]                 what is remembered of which book, on which card, and without one
 *   pages power SEED                 what is remembered outlives a loss of power at every write */
#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>
#include "limit.h"
#define close books_close /* unistd.h has one, too */
#include "../os/src/books.c"
#include "nand.h"
#include "turns.h"
#include "letterfile.h"
#undef f_size
#undef f_tell

/* ---------- the system ---------- */

uint32_t load(const char *name, void *to, uint32_t room) { return letter_file(name, to, room); }
struct settings set = { .backlight = 7 };
THEMES themes[] = { { .name = "T", .bg = 1, .text = 0xffff } };
const struct theme *T = themes;
int theme_idx, ui_scroll, keys_seek, stores = 3, theme_away;
uint32_t store_rev = 1;
char file_dir[256] = "Books", file_name[256] = "a.txt";
static uint32_t now = 1000000;
static int drawing, drawn, asleep, unseen;
static char said[64];
static const char *what = "";
static uint32_t rng = 1;
static uint32_t rnd(uint32_t n) { rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5; return n ? rng % n : 0; }

static void bad(const char *why)
{
	printf("FAILED: %s (%s; at %u, page %u to %u of %u to %u, mode %d)\n", why, what, book.h.place, b.from, b.to, b.t0, b.t1, b.mode);
	exit(1);
}
void sim_must(int ok, const char *why) { if (!ok) bad(why); }
static uint64_t work_us; /* since then the program is at work */
uint32_t clock_ms(void) { return now + (uint32_t)((time_us() - work_us) / 1000); }
void wdt_feed(void) { turns_feed(); }
void delay(uint32_t units) { now += units; }
void backlight_on(uint8_t v) { if (v < 2 || v > 10) bad("brightness"); }
const struct theme *ui_theme(int i) { (void)i; return themes; }
void app_say(const char *s) { strcpy(said, s); }
int ui_told(void) { return now % 7 == 0; } /* now and then */
void app_awake(void) { asleep = 0; }
static int asked;
void app_ask(const struct icon *sign, const char *name, const char *line, const char *deed) { (void)sign, (void)name, (void)line, (void)deed; asked = 1; }
int store_of(const char *path) { return !strncmp(path, "1:", 2); }
static int writable, due, heard, large; /* the own storage: can it be written, and would that take long? Does a song play, one with little time in memory? */
static int shut; /* why it can't be written: 0 = this version only reads it, 1 = it has closed for now, -1 = for good */
const char *own_file(const char *name)
{
	static char p[40];
	sprintf(p, "1:%s", name);
	return writable || shut > 0 || (shut && !(stores & 1)) ? p : stores & 1 ? p + 2 : 0;
}
const char *no_save(const char *path) { return path && writable ? "Can't save: is it full?" : "Built-in: see Settings"; }
struct song song;
int np_paused;
uint32_t player_needs(void) { return heard ? 40000 : 0; }
void player_fill(void) { song.fill = heard ? INBUF - now * 40 % 2048 : 0; } /* it reads 2 KB at a time, every 51 ms */
void song_first(FATFS *fs) { f_unload(fs); song.fill = INBUF - 516; }
int sounding(void) { return heard; }
int nand_due(void) { return due; }
int save_later(void) { return due || (heard && large); }
static int saved;
void settings_save(void) { saved++; }
uint8_t next_value(int v, int n) { return (uint8_t)((v + 1) % n); }
const char *tr_copy(const char *s) { return s; }
void light_step(void) {}
uint32_t name_sum(const char *s, int bits) { uint32_t h = 2166136261u; for (; *s; s++) h = (h ^ (uint8_t)*s) * 16777619u; return h; (void)bits; }
void path_join(char *o, const char *d, const char *n) { sprintf(o, "%s/%s", d, n); }
void path_up(char *path) { char *p = strrchr(path, '/'); p = p ? p : path; p[p == path] = 0; }
int same_name(const char *a, const char *b) { return !strcasecmp(a, b); }
uint16_t app_next; /* the program that makes the text of an EPUB (epub_test.py): none of these is one */
void pretty_name(char *o, int cap, const char *n) { size_t l = strlen(n); l = l < (size_t)cap ? l : (size_t)cap - 1; memcpy(o, n, l); o[l] = 0; }
void num_str(char *s, uint32_t v) { sprintf(s, "%u", v); }
static uint16_t screen[LCD_H][LCD_W];
void lcd_blit(int x, int y, int w, int h, const uint16_t *p) { for (int j = 0; j < h; j++) memcpy(&screen[y + j][x], p + j * w, (size_t)w * 2); }
static void fits(const char *s, int room) { if (g_width(&f_body, s) > room) { printf("%s: ", s); bad("text too wide"); } }
int ui_status(const char *s, uint16_t c) { g_text(&f_body, 6, 2, s, c); return 100; }
void ui_mark(int y) { g_rrect(4, y, LCD_W - 12, 21, 7, T->sel); }
void ui_center(int y, const struct font *f, const char *s, uint16_t c) { fits(s, LCD_W - 8); g_text(f, 4, y, s, c); }
void ui_row(int y, const struct icon *icon, const char *s, const char *meta, int sel)
{
	int mw = g_width(&f_body, meta), x = icon ? 27 : 11;
	if (icon) { g_icon(icon, 11, y + 4, T->text); fits(s, (mw ? 111 - mw : 116) - x); }
	g_text(&f_body, x, y + 2, s, sel ? T->sel_text : T->text);
	g_text(&f_body, 112 - mw, y + 2, meta, T->dim);
}
void scroll_bar(int at, int sight, int all) { if (at < 0 || (at && at > all - sight)) bad("the bar of a list"); }
void style_waves(void) {}
int ui_below(int n, const struct icon *sign, const char *text, const char *play, const char *next)
{
	(void)play, (void)next;
	if (n < 3) g_icon(sign, 48, 72, T->accent);
	g_text(&f_body, 4, 126, text, T->dim);
	return 0;
}
int ui_button(int x, int y, const struct icon *sign, const char *word) { g_icon(sign, x < 0 ? 90 : x, y, T->text); return word ? g_text(&f_body, x < 0 ? 100 : x + 20, y, word, T->text) : x + 17; }
/* The image (glyphs.c): our own letters, as they are; and the font of the original system, made up: letters of all widths, but joined Arabic ones as wide as alone */
static int no_font;
static uint8_t made_up(uint32_t at)
{
	uint32_t c = at / 33;
	return at % 33 < 32 ? (uint8_t)(c * 37 + at) : c >= 0x3041 && c < 0xd7a4 ? 14 : c >= 0xfb50 && c < 0xff00 ? 6 : (uint8_t)(3 + (c ^ c >> 5) % 12);
}
int nand_system(uint32_t sector, uint32_t count, void *buf)
{
	static struct { char name[16]; uint32_t sector, bytes, more[2]; } list[16] = { { "NOCLETTRART", 16, 0, { 0 } }, { "UNICODE FON", 0, 0x10000 * 33, { 0 } } };
	static uint8_t ours[1 << 20];
	uint32_t first = list[1].sector;
	if (no_font) return -1;
	if (!first) {
		FILE *f = fopen(ARTDIR "/letters.art", "rb");
		if (!f || !(list[0].bytes = (uint32_t)fread(ours, 1, sizeof(ours), f)) || fgetc(f) != EOF) bad("our letters are not there");
		fclose(f);
		first = list[1].sector = 16 + (list[0].bytes + 511) / 512;
	}
	waited_us += 200 * count;
	for (uint8_t *out = buf; count--; sector++, out += 512) {
		if (sector < first) memcpy(out, sector >= 16 ? ours + (sector - 16) * 512 : (const uint8_t *)list, 512);
		else for (uint32_t i = 0; i < 512; i++) out[i] = made_up((sector - first) * 512 + i);
	}
	return 0;
}
static void one_scene(void) { g_grad(T->bg, T->bg2); app_books.scene(); }
void app_draw(int y, int h)
{
	if (unseen) return;
	drawing = 1;
	gfx_box(one_scene, 0, y, LCD_W, h);
	drawing = 0;
	drawn++;
}

/* ---------- the storages: a book, and the files with the places, in the player and on the card ---------- */

static struct disk { uint8_t *data; uint32_t size, room; int there; } text, own, card;
static uint32_t stock = 1;      /* the card is another one, or was away: older files are worth nothing */
static int fail_every;          /* one access in so many fails */
static int fail_next;           /* the next one to the places does */
static int fail_after = -1;     /* after so many more to the book all of them do */
static int full, locked;        /* there is no room, on the card (1) or in the player (2); the card takes nothing */
int can_write(int store) { return store ? writable : stores & 1 && !locked; }
const char *or_closed(const char *text) { return text; }
static int cut_at, cut_how;     /* the power goes at this write */
static int writes, pressing;    /* pressing: this is the answer to a key */
static jmp_buf off;
static unsigned long reads;
/* A sector of the own storage may hold 1024 bytes. What is less stays in FatFs's memory, and is written when another one is needed. */
static struct { int dirty; uint32_t at; uint8_t data[1024]; } window;

static struct disk *disk_of(FIL *f) { return f != &places ? &text : f->dir_sect ? &own : &card; }
static int on_card(struct disk *d) { return d == &card || (d == &text && !store_of(file_dir)); }
static int broken_now(FIL *f)
{
	struct disk *d = disk_of(f);
	if (drawing) bad("an access in the middle of drawing");
	if (!f->obj.id || (on_card(d) && (f->obj.id != (WORD)stock || !(stores & 1))) || f->err || !d->there) return 1;
	if (d == &text && !fail_after) return f->err = 1;
	if (d == &text && fail_after > 0) fail_after--;
	if ((fail_next && d != &text) || (fail_every && !rnd((uint32_t)fail_every))) { fail_next = 0; return f->err = 1; }
	return 0;
}
static void written_at(struct disk *d, uint32_t o, const uint8_t *p, uint32_t n)
{
	if (++writes == cut_at) {
		/* On the card the sector is the old one, the new one, half of each, or worth nothing. The own storage is careful (nand.c):
		 * the old one, or the new one */
		uint32_t part = cut_how == 0 ? 0 : cut_how == 1 ? n : d == &own ? n * (uint32_t)(cut_how & 1) : rnd(n);
		memcpy(d->data + o, p, part);
		if (cut_how == 3 && d == &card) for (uint32_t i = 0; i < n; i++) d->data[o + i] = (uint8_t)rnd(256);
		longjmp(off, 1);
	}
	memcpy(d->data + o, p, n);
}
static void flush(void)
{
	if (window.dirty) written_at(&own, window.at, window.data, 1024);
	window.dirty = 0;
}
static void move_to(uint32_t at)
{
	if (window.dirty && window.at == at) return;
	flush();
	memcpy(window.data, own.data + at, 1024);
	window.at = at;
}
FRESULT f_open(FIL *f, const char *path, BYTE how)
{
	static FATFS volume;
	struct disk *d = f != &places ? &text : store_of(path) ? &own : &card;
	if (drawing) bad("a file is opened in the middle of drawing");
	if ((d != &text) != !strcmp(path + 2 * store_of(path), BOOK_PLACES)) bad("another file is opened");
	memset(f, 0, sizeof(*f));
	if (on_card(d) && !(stores & 1)) return FR_NOT_READY;
	if (fail_every && !rnd((uint32_t)fail_every)) return FR_DISK_ERR;
	if (how & FA_WRITE && (d == &own ? !writable : locked)) return FR_WRITE_PROTECTED;
	if (!d->there && how & FA_OPEN_ALWAYS) {
		if (heard && large && !pressing) bad("a large song is interrupted by a new file");
		d->there = 1, d->size = 0;
	}
	if (!d->there) return FR_NO_FILE;
	f->obj.id = on_card(d) ? (WORD)stock : 1;
	f->obj.fs = &volume;
	volume.n_fatent = 9000;
	volume.last_clst = rnd(9000);
	f->obj.objsize = d->size;
	f->flag = how;
	f->dir_sect = d == &own;
	return FR_OK;
}
FRESULT f_lseek(FIL *f, FSIZE_t to)
{
	struct disk *d = disk_of(f);
	if (broken_now(f)) return FR_DISK_ERR;
	if (to > d->size) {
		if (f->flag & FA_WRITE && !(full & (d == &own ? 2 : 1))) {
			for (uint32_t i = d->size; i < to; i++) d->data[i] = (uint8_t)rnd(256); /* whatever was there */
			f->obj.objsize = d->size = (uint32_t)to;
		} else {
			to = d->size;
		}
	}
	f->fptr = to;
	return FR_OK;
}
FRESULT f_read(FIL *f, void *p, UINT n, UINT *br)
{
	struct disk *d = disk_of(f);
	*br = 0;
	reads++;
	turns_read(f->fptr, n);
	if (broken_now(f)) return FR_DISK_ERR;
	if (n > d->size - f->fptr) n = d->size - (UINT)f->fptr;
	if (d == &own && n < 1024) move_to((uint32_t)f->fptr & ~1023u);
	memcpy(p, d->data + f->fptr, n);
	if (d == &own && window.dirty && window.at >= f->fptr && window.at < f->fptr + n) memcpy((uint8_t *)p + window.at - f->fptr, window.data, 1024);
	f->fptr += n;
	*br = n;
	return FR_OK;
}
FRESULT f_write(FIL *f, const void *p, UINT n, UINT *bw)
{
	struct disk *d = disk_of(f);
	*bw = 0;
	if (d == &text || n != 512 || f->fptr % 512 || f->fptr + n > RECORDS * 512) bad("a write elsewhere");
	if (heard && due && !pressing) bad("a song is interrupted");
	if (heard && song.fill < INBUF - 700) bad("a song is short of sound if this takes long");
	if (broken_now(f)) return FR_DISK_ERR;
	if (!(f->flag & FA_WRITE)) return FR_DENIED;
	if (d == &own) {
		move_to((uint32_t)f->fptr & ~1023u);
		memcpy(window.data + f->fptr % 1024, p, n);
		window.dirty = 1;
	} else {
		written_at(d, (uint32_t)f->fptr, p, n);
	}
	f->fptr += n;
	*bw = n;
	return FR_OK;
}
FRESULT f_sync(FIL *f) { return broken_now(f) ? FR_DISK_ERR : FR_OK; }
FRESULT f_unload(FATFS *fs) { (void)fs; if (window.dirty && broken_now(&places)) return FR_DISK_ERR; flush(); return FR_OK; }
FRESULT f_close(FIL *f) { f->obj.id = 0; return FR_OK; }
FRESULT f_unlink(const char *path)
{
	struct disk *d = strcmp(path + 2 * store_of(path), BOOK_PLACES) ? &text : store_of(path) ? &own : &card;
	if (!d->there || (on_card(d) ? !(stores & 1) || locked : !writable)) return FR_DENIED;
	d->there = 0;
	return FR_OK;
}

/* ---------- a program is started afresh each time ---------- */

/* The longest time without an answer to a button: to open a book, for a key, a step in between. STEP=MS tells about longer ones */
static unsigned most_ms[3];
static uint32_t worked; /* so much of the time since the last step */
static unsigned pass(void) /* what has been done took its time, and the clock never goes back */
{
	unsigned ms = (unsigned)((time_us() - work_us) / 1000);
	now += ms;
	worked += ms;
	work_us = time_us();
	return ms;
}
static void ask(void) { wdt_feed(); pass(); }
static void answered(int which)
{
	unsigned ms = pass();
	if (ms > most_ms[which]) most_ms[which] = ms;
	if (getenv("STEP") && ms > (unsigned)atoi(getenv("STEP"))) printf("%s %s: %u ms, page %u to %u, mode %d, code %d\n", what, which ? which > 1 ? "step" : "key" : "opened", ms, b.from, b.to, b.mode, b.code);
}

static int begin(void)
{
	memset(&b, 0, sizeof b); memset(&file, 0, sizeof file); memset(&places, 0, sizeof places); memset(buf, 0, sizeof buf);
	memset(pages, 0, sizeof pages); memset(page, 0, sizeof page); memset(texts, 0, sizeof texts); memset(draft, 0, sizeof draft); memset(chap, 0, sizeof chap);
	memset(&book, 0, sizeof book); memset(&seg, 0, sizeof seg); memset(&scan, 0, sizeof scan); memset(item, 0, sizeof item);
	T = themes;
	pressing = 1;
	ask();
	int ok = app_books.open();
	answered(0);
	pressing = 0;
	if (ok) app_draw(0, LCD_H);
	else app_books.close();
	return ok;
}
static void end(void) /* after Back, or because the player is switched off */
{
	pressing = 1;
	app_books.close();
	pressing = 0;
	if (T != themes) bad("the colours are not given back");
	window.dirty = 0; /* what was not written when it could be is lost */
}
static int key_of(int k)
{
	pressing = 1;
	ask();
	int more = app_books.key(k);
	if (asked && rnd(2)) more = app_books.key(KEY_YES); /* and the answer */
	answered(1);
	asked = pressing = 0;
	return more;
}
static void press(int k, uint32_t wait) { now += wait; if (!key_of(k)) bad("it ends"); }
static void go(int m, int row) { enter(m, row); redraw(); } /* to another list at once, */
static void play(void) { app_books.key(KEY_PLAY); }         /* and what is chosen there */
static void tick_once(void) { ask(); app_books.tick(); answered(2); }
static void ticks(int n, uint32_t ms) /* so long after one another, or after a key: the work is a part of that */
{
	while (n--) {
		pass();
		now += worked < ms ? ms - worked : 0;
		worked = 0;
		tick_once();
	}
}
static void read_file(struct disk *d, const char *name)
{
	FILE *f = fopen(name, "rb");
	if (!f) { perror(name); exit(1); }
	fseek(f, 0, SEEK_END);
	d->size = (uint32_t)ftell(f);
	rewind(f);
	if (d->room < d->size + 4096) d->data = realloc(d->data, d->room = d->size * 2 + 4096);
	if (fread(d->data, 1, d->size, f) != d->size) exit(1);
	fclose(f);
	d->there = 1;
}

/* What must be true of every page */
static uint32_t check_page(void)
{
	uint32_t h = b.from * 31 + b.to;
	int y = 0, n = 0;
	if (b.broken || b.failed) bad("broken");
	if (book.h.n > MARKS) bad("too many bookmarks");
	if (b.t1 > b.t0 && b.to <= b.from) bad("an empty page");
	for (const struct row *r = page; r->y; r++, n++) {
		const struct font *f = &fonts[r->set];
		if ((r->kind == TEXT || r->kind >= PART) && r->set != FACE_TEXT && (r->kind != NUMBER || r->set != FACE_LONG)) bad("letters of another size");
		const char *words = texts[r - page];
		if (n >= MOST - 1) bad("too many lines");
		if (strlen(words) >= LINE) bad("a long line");
		if (r->first && (!b.begins || r->kind || r->in < 8 || !r[1].y || r[1].in != r->in || r[1].kind || r[1].first || !capital(r->first))) bad("a large letter that has no place");
		if (r->y < y + (y ? 14 : 1) || r->y + f->height > BOTTOM) bad("lines too close, or too low");
		if (r->in + g_width(f, words) > (r->kind ? HEADING : WIDE)) { printf("[%s] %d+%d ", words, r->in, g_width(f, words)); bad("a wide line"); }
		y = r->y;
		for (const char *s = words; *s; s++) h = (h ^ (uint8_t)*s) * 16777619u;
		h = (h ^ (uint32_t)(r->in << 16 | r->y << 8 | r->kind)) * 16777619u + r->first;
	}
	return h;
}

struct seen { uint32_t from, to, hash; };
static struct seen *list;
static uint32_t listed, list_room;
static void take(void)
{
	if (listed == list_room) list = realloc(list, sizeof(*list) * (list_room = list_room * 2 + 1024));
	list[listed++] = (struct seen){ b.from, b.to, check_page() };
}
static void same(uint32_t i, const char *why)
{
	if (b.from != list[i].from || b.to != list[i].to || check_page() != list[i].hash) {
		printf("page %u should be %u to %u: ", i, list[i].from, list[i].to);
		bad(why);
	}
}
static uint32_t find_seen(uint32_t p)
{
	uint32_t lo = 0, hi = listed - 1;
	while (lo < hi) { uint32_t m = (lo + hi + 1) / 2; if (list[m].from <= p) lo = m; else hi = m - 1; }
	return lo;
}

static void show(int size, int print)
{
	books_kept.told = 1;
	books_kept.like[TYPE] = (uint8_t)size;
	if (!begin()) { printf("refused\n"); return; }
	printf("text %d %d %d %d %u %u\n", b.code, b.wrap, b.spaced, b.marks, b.t0, b.t1);
	listed = 0;
	find(b.t0);
	book.h.place = b.from;
	for (;;) {
		take();
		if (print) {
			printf("page %u %u\n", b.from, b.to);
			for (const struct row *r = page; r->y; r++) {
				const char *words = texts[r - page];
				char large[8] = "";
				if (r->first) put(large, r->first);
				printf("%d %d %d %d %s%s\n", r->kind, r->in, r->y, g_leftward(words), large, words + (r->kind != RULE) * 2);
			}
		}
		if (b.to >= b.t1) break;
		uint32_t to = b.to;
		press(KEY_NEXT, 1000);
		if (b.from != to) bad("text is lost between two pages");
	}
	said[0] = 0;
	press(KEY_DOWN, 1000);
	if (strcmp(said, "The end")) bad("no end");
	for (uint32_t i = listed - 1; i--; ) { press(i & 1 ? KEY_PREV : KEY_MENU, 1000); same(i, "another page on the way back"); }
	said[0] = 0;
	press(KEY_PREV, 1000);
	if (strcmp(said, "The beginning")) bad("no beginning");
	if (b.t1 > b.t0) {
		while (!b.all) ticks(1, 1);
		if (b.counted <= COUNTED && before(b.counted) != listed) { printf("%u for %u: ", before(b.counted), listed); bad("pages counted wrongly"); }
		for (int i = 0; i < 200; i++) {
			uint32_t p = b.t0 + rnd(b.t1 - b.t0), n = find_seen(p);
			find(p);
			same(n, "another page from afar");
			if (b.counted <= COUNTED && before(b.in_segment) + b.in_page != n) bad("another number");
			if (i % 40 == 0) { /* the size changes and comes back */
				settle();
				uint32_t place = book.h.place;
				go(MENU, M_SIZE);
				for (int k = 0; k < TYPES; k++) {
					play();
					if (place < b.from || place >= b.to) bad("another place in another size");
					check_page();
				}
				go(READ, 0);
				same(n, "another page after a change of the size");
				while (!b.all) ticks(1, 1);
			}
		}
	}
	printf("pages %u\n", listed);
	for (int i = 0; i < b.chaps; i++) printf("chapter %u %d\n", chap[i] & ~FINER, chap[i] & FINER ? 2 : 1);
	end();
}

static void letters(int size, const char *name)
{
	FILE *f = fopen(name, "r");
	unsigned c;
	char s[8] = "a";
	book.h.like[TYPE] = (uint8_t)size;
	take_face();
	for (int i = 0; i < FACES; i++) printf("%d %d ", fonts[i].height, line_of(i));
	printf("\n");
	while (f && fscanf(f, "%u", &c) == 1) {
		put(s + 1, c);
		printf("%u ", c);
		for (int i = 0; i < FACES; i++) printf("%d ", g_width(&fonts[i], s) - g_width(&fonts[i], "a"));
		printf("%d %u %d %s\n", ff_wtoupper(c) == c, g_plain(c) & 255, typeface_beside(&face, c), s + 1);
	}
}

static void names(void)
{
	books_kept.told = 1;
	if (!begin()) { printf("refused\n"); return; }
	while (!b.all) ticks(1, 1);
	for (int i = 0; i < b.chaps; i++) { go(CHAPS, i); printf("chapter %s\n", item[b.sel - b.top].name); }
	for (int i = 0; i < b.chaps && book.h.n < MARKS - 1; i++) { /* a bookmark where each of them begins, as for a page that begins there, and one for the next page */
		uint32_t o = chap[i] & ~FINER;
		find(o);
		while (o > b.t0 && at(o - 1) != '\n') o--;
		while (o > b.t0 && at(o - 1) == '\n') o--;
		if (!book.h.n || book.mark[book.h.n - 1] != o) book.mark[book.h.n++] = o;
		if (b.to < b.t1) book.mark[book.h.n++] = b.to;
	}
	for (int i = 0; i < book.h.n; i++) { go(SAVED, i + 1); printf("mark %s\n", item[b.sel - b.top].name); }
	end();
}

static void big(void)
{
	books_kept.told = 1;
	reads = 0;
	if (!begin()) { printf("refused\n"); return; }
	unsigned long opened = reads;
	reads = 0;
	for (int i = 0; i < 12; i++) {
		find(b.t0 + (uint32_t)((uint64_t)(b.t1 - b.t0) * rnd(1000) / 1000));
		settle();
		listed = 0;
		take();
		for (int k = 0; k < 40 && b.to < b.t1; k++) { uint32_t to = b.to; press(KEY_NEXT, 1000); if (b.from != to) bad("text is lost"); take(); }
		for (uint32_t k = listed - 1; k--; ) { press(KEY_PREV, 1000); same(k, "another page on the way back"); }
	}
	printf("read %lu times to open it, then %lu\n", opened, reads);
	end();
}

/* ---------- how long it takes, and what trouble leaves behind ---------- */

static void slow(void)
{
	books_kept.told = 1;
	memset(most_ms, 0, sizeof(most_ms));
	int there = begin();
	unsigned one = 0;
	for (int i = 0; there && i < 16; i++) {
		if (i == 8) one = most_ms[1], most_ms[1] = 0;
		find(b.t0 + (uint32_t)((uint64_t)(b.t1 - b.t0) * (uint32_t)(i % 8) / 8));
		settle();
		now += 1000;
		for (int k = 0; k < (i < 8 ? 6 : 60); k++) { press(k < (i < 8 ? 3 : 30) ? KEY_NEXT : KEY_PREV, i < 8 ? 1000 : 100); ticks(i < 8 ? 4 : 1, 10); }
	}
	printf("%s: %u ms, %u ms, %u ms, %u ms\n", there ? "opened" : "refused", most_ms[0], one, most_ms[1], most_ms[2]);
	if (there) end();
}

static void trouble(void)
{
	int times = 0;
	books_kept.told = 1;
	if (!begin()) { printf("refused\n"); return; }
	listed = 0;
	for (find(b.t0);; find(b.to)) { take(); if (b.to >= b.t1) break; }
	for (uint32_t i = 0; i < listed; i += 61)
		for (int n = 0;; n++) {
			seg.to = b.got = 0;
			fail_after = n;
			find(list[i].from);
			fail_after = -1;
			if (!b.broken) break;
			times++;
			book.h.place = list[i].from;
			press(KEY_NEXT, 1000); /* it tries the same page again */
			for (uint32_t k = i; same(k, "another page after trouble"), k + 1 < listed && k < i + 90; k++) find(b.to);
		}
	printf("PASS trouble: %d times, %u pages\n", times, listed);
	end();
}

/* ---------- anything at any time ---------- */

/* The page on show is the one that everybody finds who comes to it afresh, whatever could not be read before. */
static void afresh(void)
{
	uint32_t from = b.from, to = b.to;
	int every = fail_every;
	if (b.broken || b.t1 <= b.t0) return;
	fail_every = 0;
	seg.to = 0;
	ask();
	find(from);
	if (!b.broken && (b.from != from || b.to != to)) bad("another page after trouble");
	fail_every = every;
}

static void fuzz(const char *amount, char **name, int names)
{
	static const uint8_t keys[] = { KEY_NEXT, KEY_NEXT, KEY_PREV, KEY_MENU, KEY_DOWN, KEY_DOWN, KEY_BACK, KEY_PLAY, KEY_PLAY, KEY_FWD, KEY_RWD };
	unsigned long files = 0, refused = 0, presses = 0, lost = 0;
	while (go_on(amount, files)) {
		what = name[rnd((uint32_t)names)];
		uint32_t seed = rng;
		read_file(&text, what);
		uint32_t n = text.size, how = rnd(8);
		if (how == 0) n = text.size = rnd(n + 1);
		for (uint32_t i = how < 5 && n ? rnd(how == 1 ? n / 4 + 1 : 20) : 0; i; i--) text.data[rnd(n)] = (uint8_t)(rnd(3) ? rnd(256) : (uint8_t)"\r\n #*\t\0-"[rnd(8)]);
		if (how == 2 && n > 2) memmove(text.data, text.data + 1, --text.size); /* halves of letters */
		if (how == 3 && n > 600) { uint32_t a = rnd(n - 512), z = a + rnd(n - a); memset(text.data + a, "\n -a#\r\0\xff"[rnd(8)], z - a); }
		strcpy(file_dir, rnd(2) ? "Books" : "1:Books");
		sprintf(file_name, "%u.txt", rnd(300));
		stores = rnd(4) ? 3 : 2;
		writable = rnd(4) > 0;
		shut = (int)rnd(3) - 1;
		struct disk *d = rnd(2) ? &own : &card;
		if (rnd(16) == 0) for (int i = 0; i < 40; i++) d->data[rnd(RECORDS * 512)] = (uint8_t)rnd(256);
		if (rnd(64) == 0) { d->there = 0; stores = 3; full = (int)rnd(4); }
		if (rnd(64) == 0) memset(&books_kept, 0, sizeof books_kept);
		locked = rnd(32) == 0;
		if (!store_of(file_dir)) stores = 3;
		files++;
		if (rnd(3) == 0) fail_every = 1 + (int)rnd(rnd(2) ? 200 : 20);
		if (!begin()) { refused++; full = fail_every = 0; continue; }
		heard = (int)rnd(2);
		large = !rnd(3);
		due = (int)rnd(2);
		for (int i = 0; i < 60; i++) {
			int k = keys[rnd(sizeof keys)], many = rnd(6) ? 1 : (int)rnd(40), more = 1;
			while (many-- && more) {
				now += rnd(5) ? 100 : rnd(3000);
				presses++;
				more = key_of(k);
				if (page[MOST - 1].y) bad("too many lines");
				uint32_t then = now;
				tick_once();
				if (keys_seek != (then - b.hold_t < 300)) bad("held keys");
			}
			if (!more) break;
			for (uint32_t w = b.mode == CHAPS && rnd(4) == 0 ? 400 : rnd(6); w; w--) {
				uint32_t was = b.mode == CHAPS && b.chaps ? leads(b.sel) : 0;
				now += rnd(400);
				ui_scroll++;
				tick_once();
				if (was && (b.sel >= b.chaps || leads(b.sel) != was)) bad("another chapter where one has just looked");
			}
			if (rnd(300) == 0) now += rnd(4000000);
			if (rnd(40) == 0) writable ^= 1;
			if (store_of(file_dir) && rnd(40) == 0) { stores ^= 1; stock++; store_rev += stores & 1; lost++; }
			if (rnd(40) == 0) { stock++; store_rev++; }
			if (!b.broken && b.t1 > b.t0 && (b.to <= b.from || b.to > b.t1)) bad("an empty page");
			if (b.mode >= MENU && entries() && (b.sel >= entries() || b.sel < b.top || b.sel >= b.top + ROWS)) bad("a row that is not there");
			if (book.h.n > MARKS || b.percent < 0 || b.percent > 100) bad("a number");
			app_draw(0, LCD_H);
			if (rnd(20) == 0) afresh();
		}
		afresh();
		end();
		fail_every = full = locked = heard = large = 0;
		(void)seed;
	}
	printf("opened after %u ms at most, keys answered after %u, a step took %u; %lu ms without the watchdog\n", most_ms[0], most_ms[1], most_ms[2], turns_unfed / TURNS_PER_MS);
	what = "all of them";
	if (most_ms[0] > 1500 || most_ms[1] > 2000 || most_ms[2] > 700) bad("it takes too long"); /* most of them are damaged: a whole one opens within half a second */
	printf("PASS fuzz: %lu files (%lu refused), %lu keys, %lu cards pulled or put in\n", files, refused, presses, lost);
}

/* ---------- what is remembered ---------- */

static void some_text(uint32_t size)
{
	if (text.room < size) text.data = realloc(text.data, text.room = size);
	text.there = 1;
	text.size = size;
	for (uint32_t i = 0; i < size; i++) text.data[i] = i % 7 ? 'a' + (uint8_t)(i % 26) : i % 700 ? ' ' : '\n';
}
static void open_book(const char *dir, const char *name, uint32_t size)
{
	strcpy(file_dir, dir);
	strcpy(file_name, name);
	some_text(size);
	what = name;
	if (!begin()) bad("cannot open");
}
static uint32_t read_to(uint32_t p) /* reads there, long enough for it to be written, and closes the book */
{
	find(p);
	settle();
	p = b.from;
	ticks(3, 1000);
	end();
	return p;
}
static void must(int ok, const char *why) { if (!ok) bad(why); }
static void other_card(int in) { stock++; store_rev++; stores = in ? 3 : 2; }
static void nothing_known(void) { memset(&books_kept, 0, sizeof books_kept); own.there = card.there = 0; }
static void known(const char *dir, int name, uint32_t size, uint32_t place, const char *why)
{
	char s[16];
	sprintf(s, "%d.txt", name);
	open_book(dir, s, size);
	must(book.h.place == place, why);
	end();
}

static int mad = 500; /* so many records that are nonsense */

/* What the file knows, in the player and on the card */
static void one_file(struct disk *d)
{
	uint32_t was[140], p;
	char name[16];
	d->there = 1; /* nothing in it is whole, but some of it looks well */
	memset(d->data, 1, d->size = RECORDS * 512);
	open_book("Books", "1.txt", 90000);
	must(book.h.place == 0 && !book.h.like[LOOK] && !book.h.like[TYPE] && !book.h.like[SPEED], "something is known of a new book");
	end();
	nothing_known();
	open_book("Books", "1.txt", 90000);
	ticks(3, 1000);
	settle();
	ticks(3, 1000);
	must(!own.there && !card.there, "a file is made before there is anything to remember");
	find(1000);
	settle();
	ticks(3, 1000);
	must(d->there && d->size == RECORDS * 512, "the file is not made in one piece");
	must(own.there != card.there, "one file is enough");
	end();
	memset(&books_kept, 0, sizeof books_kept);
	d->size = 0; /* the power went away just when it was made */
	open_book("Books", "1.txt", 90000);
	must(book.h.place == 0 && d->there && !d->size, "an empty file is no place to read from, and none to write to before it is time");
	go(MENU, M_LOOK); play(); play();
	go(MENU, M_TURN); play();
	go(READ, 0);
	p = read_to(40000);
	memset(&books_kept, 0, sizeof books_kept); /* the player was off */
	open_book("Books", "1.txt", 90000);
	must(book.h.place == p && book.h.like[LOOK] == 2 && book.h.like[SPEED] == 1, "forgotten");
	end();
	open_book("Books", "2.txt", 5000);
	must(book.h.place == 0 && book.h.like[LOOK] == 2, "another book: the taste stays, the place does not");
	end();
	known("Books/Moved", 1, 90000, p, "the same book in another folder");
	known("Books/Moved", 1, 70000, 0, "another book of that name");
	open_book("Books", "1.txt", 180000);
	must(book.h.place + 2 >= 2 * p && book.h.place <= 2 * p + 2 && b.from <= book.h.place && b.to > book.h.place, "a file that has grown");
	end();
	open_book("Books", "1.txt", 90000);
	find(60000);
	settle();
	p = b.from;
	fail_next = 1;
	ticks(3, 1000);
	end();
	memset(&books_kept, 0, sizeof books_kept);
	known("Books", 1, 90000, p, "one failure, and the place is not saved");
	nothing_known(); /* and what a hundred and forty books leave */
	for (int i = 0; i < 140; i++) {
		sprintf(name, "%d.txt", i);
		open_book("Books", name, 20000);
		must(book.h.place == 0, "a new book is known");
		was[i] = read_to(100 + (uint32_t)i * 130);
	}
	memset(&books_kept, 0, sizeof books_kept);
	for (int i = 139; i >= 0; i--) known("Books", i, 20000, i >= 12 ? was[i] : 0, "the books read last are to be known, and no others");
	/* records that are whole, but mad */
	for (int i = 0; i < mad; i++) {
		open_book("Books", "5.txt", 20000 + rnd(20000));
		struct book_record r = book;
		end();
		for (uint32_t k = 2 + rnd(5) * !rnd(2); k < 127; k++) if (k != 3) ((uint32_t *)&r)[k] = rnd(2) ? rnd(0xffffffff) : rnd(40000);
		r.h.turn = 1000000 + (uint32_t)i;
		if (!rnd(4)) r.h.size = 0;
		r.sum = sum(&r);
		memcpy(d->data + 512 * rnd(RECORDS), &r, 512);
		open_book("Books", "5.txt", 20000);
		check_page();
		go(MENU, M_MARKS);
		play();
		for (int k = 0; k < 5; k++) { press(KEY_MENU, 1000); ticks(2, 30); }
		play();
		check_page();
		end();
	}
	nothing_known();
}

static void places_kept(void)
{
	char name[16];
	uint32_t was[6], p, later;
	one_file(&card);
	writable = 1;
	one_file(&own);
	/* the player keeps the places whatever happens to the card */
	open_book("Books", "1.txt", 20000);
	p = read_to(9000);
	must(own.there && !card.there, "it belongs into the player, not on the card");
	memset(&books_kept, 0, sizeof books_kept);
	other_card(1);
	known("Books", 1, 20000, p, "forgotten with another card");
	/* but a file on the card counts as long as the player has none itself */
	nothing_known();
	writable = 0;
	open_book("Books", "1.txt", 20000);
	p = read_to(7000);
	memset(&books_kept, 0, sizeof books_kept);
	writable = 1;
	known("Books", 1, 20000, p, "nobody looks on the card");
	must(!own.there, "the player begins one of its own though the card has one");
	/* also if the card is locked: then it is only read */
	nothing_known();
	writable = 0;
	open_book("Books", "1.txt", 20000);
	p = read_to(7000);
	memset(&books_kept, 0, sizeof books_kept);
	locked = 1;
	known("Books", 1, 20000, p, "nobody reads what a locked card knows");
	locked = 0;
	/* a full one: then the card has to do */
	nothing_known();
	full = 2;
	open_book("1:Books", "1.txt", 20000);
	p = read_to(8000);
	must(!own.there && card.there, "no room in the player, and nothing on the card");
	memset(&books_kept, 0, sizeof books_kept);
	known("1:Books", 1, 20000, p, "forgotten, though there was room on the card");
	/* neither: until the player is switched off, and it says so once */
	for (int i = 0; i < 4; i++) {
		nothing_known();
		writable = i < 2;
		full = i == 1 ? 2 : 3;
		locked = i == 1 || i == 3;
		if (i == 2) full = 1;
		open_book("Books", "5.txt", 20000);
		find(9000);
		settle();
		p = b.from;
		ticks(3, 1000);
		must(!card.there && !own.there, "a storage without room is left as it was");
		must(b.panel == NOWHERE, "nobody is told that nothing can be kept");
		must(!books_kept.told, "it counts as told before somebody can have read it");
		ticks(7, 1000);
		must(!b.panel && books_kept.told, "the message stays");
		end();
		known("Books", 5, 20000, p, "not even kept while the player is on");
	}
	/* the player has closed for now: what it knows counts, with a card or without one, and nobody writes on the card */
	nothing_known();
	writable = 1;
	full = locked = 0;
	open_book("1:Books", "1.txt", 20000);
	p = read_to(7000);
	writable = 0;
	for (int i = 0; i < 4; i++) {
		shut = i < 2 ? 1 : -1;
		other_card(!(i & 1));
		memset(&books_kept, 0, sizeof books_kept);
		known("1:Books", 1, 20000, p, "nobody reads what a closed player knows");
		if (i == 2) continue;
		open_book("1:Books", "1.txt", 20000);
		later = read_to(12000);
		must(!card.there, "a card is written to, though the player has only closed for now");
		memset(&books_kept, 0, sizeof books_kept);
		known("1:Books", 1, 20000, p, "a closed storage was written to");
	}
	/* for good: then the card takes its place, and what it knows is newer. What it does not know, the player may */
	other_card(1);
	open_book("1:Books", "2.txt", 20000);
	was[2] = read_to(5000);
	must(card.there, "a card does not take the place of a player that has closed for good");
	memset(&books_kept, 0, sizeof books_kept);
	known("1:Books", 1, 20000, p, "the player's places are forgotten as soon as the card has some");
	open_book("1:Books", "1.txt", 20000);
	later = read_to(12000);
	memset(&books_kept, 0, sizeof books_kept);
	known("1:Books", 1, 20000, later, "what is on the card counts more then");
	/* a card on which an earlier version has kept the places, and a player that has begun a file without it */
	nothing_known();
	shut = 0;
	for (int i = 1; i < 3; i++) {
		sprintf(name, "%d.txt", i);
		open_book("Books", name, 20000);
		was[i] = read_to(3000 + (uint32_t)i * 900);
	}
	must(card.there && !own.there, "a version that only reads has written to the player");
	writable = 1;
	other_card(0);
	memset(&books_kept, 0, sizeof books_kept);
	open_book("1:Books", "3.txt", 20000);
	was[3] = read_to(15000);
	open_book("1:Books", "1.txt", 20000);
	was[1] = read_to(16000);
	must(own.there, "nothing is kept without a card");
	other_card(1);
	for (int i = 1; i < 4; i++) {
		memset(&books_kept, 0, sizeof books_kept);
		known("1:Books", i, 20000, was[i], i == 2 ? "what a card knows from an earlier version is forgotten" : "what the player knows is newer");
	}
	writable = full = locked = 0;
	/* the player's own books: without a card, with one, with another */
	nothing_known();
	other_card(0);
	for (int i = 0; i < 6; i++) {
		sprintf(name, "%d.txt", i);
		open_book("1:Books", name, 20000);
		was[i] = read_to(5000 + (uint32_t)i * 900);
	}
	for (int i = 0; i < 6; i++) known("1:Books", i, 20000, i < 2 ? 0 : was[i], "without a file the last four books are to be known");
	open_book("1:Books", "5.txt", 20000);
	other_card(1);
	p = read_to(12000);
	must(card.there, "a card that was put in while reading is not used");
	known("1:Books", 5, 20000, p, "what is on the card is newer");
	open_book("1:Books", "5.txt", 20000);
	p = read_to(15000);
	other_card(0);
	open_book("1:Books", "5.txt", 20000);
	must(book.h.place == 0, "the place went with the card");
	later = read_to(700);
	other_card(1);
	known("1:Books", 5, 20000, later, "what was read without the card is newer");
	/* nowhere at first, then a card is put in: there is room for many marks again */
	other_card(0);
	nothing_known();
	open_book("1:Books", "2.txt", 20000);
	find(900);
	settle();
	ticks(3, 1000);
	must(b.homeless, "nobody knows that nothing is kept");
	other_card(1);
	for (int i = 0; i < FEW + 3; i++) {
		find((uint32_t)i * 2000);
		settle();
		go(SAVED, 0);
		play();
		ticks(3, 1000);
	}
	must(book.h.n == FEW + 3 && !b.homeless, "there are few marks though they could be kept");
	end();
	/* a song that plays while the storage has to be put in order: any write but at a key would be noticed */
	nothing_known();
	writable = heard = due = 1;
	open_book("1:Books", "1.txt", 20000);
	find(9000);
	settle();
	ticks(100, 500);
	must(b.unsaved, "it does not wait for the end of the song");
	due = 0;
	ticks(12, 500); /* the song has to have enough in memory at one of them */
	must(!b.unsaved, "it waits although the song is over");
	due = 1;
	heard = 0;
	find(11000);
	settle();
	ticks(4, 500);
	must(!b.unsaved, "it waits although nothing is heard");
	end();
	/* a song with little time in memory: a file that is there is written, a new one waits for its end */
	due = 0;
	heard = large = 1;
	open_book("1:Books", "1.txt", 20000);
	find(12000);
	settle();
	ticks(12, 500);
	must(!b.unsaved, "a large song keeps it from a file that is there");
	end();
	nothing_known();
	writable = 1;
	open_book("1:Books", "1.txt", 20000);
	find(9000);
	settle();
	ticks(100, 500);
	must(b.unsaved, "it does not wait for the end of the large song");
	large = 0;
	ticks(12, 500);
	must(!b.unsaved, "it waits although the large song is over");
	end();
	/* the card with the file goes and one without comes, while such a song plays from the player's own storage: that one gets its file later */
	nothing_known();
	writable = 0;
	open_book("1:Books", "1.txt", 20000);
	find(9000);
	settle();
	ticks(12, 500);
	must(card.there && !b.unsaved, "no file on the card");
	large = 1;
	card.there = 0;
	store_rev++;
	find(11000);
	settle();
	ticks(100, 500);
	must(b.unsaved && !b.homeless && !card.there, "it does not wait for the end of the large song when the card is another one");
	large = 0;
	ticks(12, 500);
	must(!b.unsaved && card.there, "the other card gets no file");
	large = 1;
	card.there = 0;
	store_rev++;
	find(12000);
	settle();
	ticks(12, 500);
	end();
	must(card.there, "what waits for the end of a song is not written when the book is closed");
	large = 0;
	writable = 1;
	open_book("1:Books", "1.txt", 20000);
	due = 1;
	heard = 1;
	find(13000);
	settle();
	p = b.from;
	ticks(4, 500);
	if (key_of(KEY_BACK)) bad("it goes on");
	end();
	memset(&books_kept, 0, sizeof books_kept);
	known("1:Books", 1, 20000, p, "forgotten because of a song");
	open_book("1:Books", "1.txt", 20000);
	press(KEY_NEXT, 2000);
	p = b.from;
	end();
	memset(&books_kept, 0, sizeof books_kept);
	known("1:Books", 1, 20000, p, "forgotten when the player is switched off at once");
	open_book("1:Books", "1.txt", 20000);
	go(MENU, M_LIGHT);
	press(KEY_BACK, 1000);
	must(!saved, "the settings are saved though nothing has changed");
	go(MENU, M_LIGHT);
	play();
	press(KEY_BACK, 1000);
	must(saved == 1 && !b.light, "the brightness is not saved");
	end();
	/* somebody falls asleep while the pages turn by themselves */
	heard = due = 0;
	open_book("1:Books", "6.txt", 300000);
	book.h.like[SPEED] = 1;
	press(KEY_NEXT, 1000);
	p = b.from;
	ticks(1240, 990);
	later = b.from;
	must(later > p + 5000 && book.h.back == p, "no way back to where the reader fell asleep");
	must(!b.unsaved, "and that is not kept");
	asleep = 1;
	ticks(100, 100);
	must(asleep && b.from == later, "the pages go on without a reader");
	end();
	printf("PASS places: 2 x 140 books and %d mad records, cards that come and go, no room anywhere, a song that must not stop, a reader who falls asleep\n", mad);
}

/* ---------- a loss of power ---------- */

/* Pages are turned in some books, a mark is set or removed now and then; the power goes at a write. Then every book is as it
 * was, or as it was one write before: its place, and all its marks. */
struct state { uint32_t place, n, mark[MARKS]; };
static struct state state_now(void)
{
	struct state s = { .place = book.h.place, .n = book.h.n };
	memcpy(s.mark, book.mark, s.n * sizeof(s.mark[0]));
	return s;
}
static void other_mark(struct state *s, uint32_t from, uint32_t to)
{
	uint32_t i = 0, kept_n = 0;
	for (; i < s->n; i++) if (s->mark[i] < from || s->mark[i] >= to) s->mark[kept_n++] = s->mark[i];
	if (kept_n < s->n) {
		s->mark[--s->n] = 0;
	} else if (s->n < MARKS) {
		for (i = s->n++; i && s->mark[i - 1] > from; i--) s->mark[i] = s->mark[i - 1];
		s->mark[i] = from;
	}
}
static void power(struct disk *d)
{
	enum { SOME = 12 };
	static struct state now_[SOME], before_[SOME];
	static unsigned long cuts; /* longjmp() may spoil others */
	static uint8_t good[RECORDS * 512];
	memset(now_, 0, sizeof now_);
	memset(before_, 0, sizeof before_);
	nothing_known();
	writable = d == &own;
	some_text(9000);
	books_kept.told = unseen = 1;
	for (volatile int round = 0; round < 1500; round++) {
		volatile int w = (int)rnd(SOME);
		sprintf(file_name, "%d.txt", w);
		if (!begin()) bad("cannot open");
		struct state s = state_now();
		if (memcmp(&s, &now_[w], sizeof s) && memcmp(&s, &before_[w], sizeof s)) {
			printf("%u with %u marks, not %u with %u or %u with %u: ", s.place, s.n, now_[w].place, now_[w].n, before_[w].place, before_[w].n);
			bad("something else is remembered after the power was gone");
		}
		now_[w] = before_[w] = s;
		memcpy(good, d->data, sizeof good);
		int whole = d->there; /* else it is made now, and there may be anything in it */
		writes = 0;
		cut_at = rnd(3) ? (int)rnd(12) + 1 : 0;
		cut_how = (int)rnd(4);
		if (setjmp(off)) {
			cuts++;
			for (uint32_t i = 0, n = 0; whole && i < sizeof good; i += 512) if (memcmp(good + i, d->data + i, 512) && ++n > 2) bad("more than two records have changed");
			cut_at = window.dirty = pressing = part_runs = 0;
			memset(&books_kept, 0, sizeof books_kept);
			books_kept.told = 1;
			continue;
		}
		for (int i = 0; i < 6; i++) { /* what is to be written is known before */
			if (rnd(4) == 0) {
				press(KEY_PLAY, 5000);
				go(SAVED, 0);
				other_mark(&now_[w], b.from, b.to);
				play();
				if (asked) app_books.key(KEY_YES);
				asked = 0;
			} else {
				find(b.to < b.t1 && rnd(5) ? b.to : b.t0 + rnd(b.t1 - b.t0));
				now_[w].place = b.from;
				settle();
			}
			ticks(5, 500);
			if (b.unsaved) ticks(4, 500); /* all pages were counted meanwhile: that is something to be kept, too */
			if (b.unsaved) bad("where the reader is waits too long to be kept");
			before_[w] = now_[w];
		}
		end();
		cut_at = 0;
	}
	printf("PASS power: 1500 times a book was read, %lu times the power went while something was written %s\n", cuts, writable ? "in the player" : "on the card");
}

/* More chapters than there is room for: every second one goes, but not while the list is on show, and it reaches to the end */
static void crowded(void)
{
	if (!begin()) bad("it cannot be opened");
	key_of(KEY_PLAY);
	while (b.sel != M_CHAPTERS) key_of(KEY_DOWN);
	key_of(KEY_PLAY);
	for (int i = 0; i < 1000; i++) {
		while (b.sel < b.chaps - 1) key_of(KEY_DOWN);
		uint32_t was = b.chaps ? leads(b.sel) : 0;
		now += 100;
		tick_once();
		if (was && (b.sel >= b.chaps || leads(b.sel) != was)) bad("the list on show became another one");
	}
	if (b.chaps < CHAPTERS / 2 || b.all) bad("so few chapters prove nothing");
	key_of(KEY_BACK);
	for (int i = 0; i < 100000 && !b.all; i++) { now += 100; tick_once(); }
	key_of(KEY_PLAY);
	if (!b.all || !b.coarse || b.mode != CHAPS || leads(b.chaps - 1) < b.t1 / 10 * 9) bad("the rest is missing");
	printf("PASS %s: %d of its chapters\n", what, b.chaps);
	afresh();
	end();
}

static void no_end(int s) { (void)s; bad("no end"); }
int main(int argc, char **argv)
{
	setvbuf(stdout, NULL, _IOFBF, 1 << 16);
	if (argc < 2 || (argc < 3 && strcmp(argv[1], "places"))) return 2;
	limit(600, no_end);
	glyphs_start();
	card.data = malloc(card.room = RECORDS * 512);
	own.data = malloc(own.room = RECORDS * 512);
	if (!strcmp(argv[1], "show") || !strcmp(argv[1], "big") || !strcmp(argv[1], "names") || !strcmp(argv[1], "slow") || !strcmp(argv[1], "trouble"))
		for (int i = argv[1][1] == 'h' ? 3 : 2; i < argc; i++) {
			what = argv[i];
			read_file(&text, what);
			nothing_known();
			printf("file %s\n", what);
			if (argv[1][1] == 'h') show(atoi(argv[2]), 1);
			else if (argv[1][0] == 'b') big();
			else if (argv[1][0] == 'n') names();
			else if (argv[1][0] == 's') slow();
			else trouble();
		}
	else if (!strcmp(argv[1], "letters")) letters(atoi(argv[2]), argv[3]);
	else if (!strcmp(argv[1], "crowded")) { read_file(&text, what = argv[2]); crowded(); }
	else if (!strcmp(argv[1], "fuzz")) { rng = (uint32_t)atoi(argv[3]) * 2654435769u | 1; fuzz(argv[2], argv + 4, argc - 4); }
	else if (!strcmp(argv[1], "places")) { mad = argc > 2 ? atoi(argv[2]) : mad; places_kept(); }
	else if (!strcmp(argv[1], "power")) { rng = (uint32_t)atoi(argv[2]) * 2654435769u | 1; power(&card); power(&own); }
	return 0;
}
