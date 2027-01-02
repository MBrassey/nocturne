/* The program that makes texts of EPUB files (os/src/epubapp.c), alone, on storages made up here.
 *   epub make FILE OUT.txt            the text that Books gets. Says why, if there is none
 *   epub draft FILE                   what is in the draft when all pages have been read
 *   epub fuzz ROUNDS SEED FILE...     each round damages a file; reads fail, there is no more room, somebody takes the memory, or it is left
 *   epub power FILE...                the power goes, at each write by turns: a text that is not whole must not look like one, and the next time all is well
 *                                     and a moment in which the storage does not answer, here and there (EVERY=1: everywhere): the text is the same
 * LOG=1: how long it takes, on a player at 96 MHz. RADIO=1: beside the radio, which needs some of the memory. NAME=what the file is called there. */
#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>
#include "limit.h"
#define close epub_close /* unistd.h has one, too */
#include "../os/src/epubapp.c"
#include "turns.h"
#undef f_size
#undef f_tell

static void failed_test(const char *what)
{
	printf("FAILED: %s\n", what);
	fflush(stdout);
	abort();
}
void sim_must(int ok, const char *what) { if (!ok) failed_test(what); }
void sim_work(unsigned us) { waited_us += us; }

/* ---------- the storages ---------- */

static struct file { char name[600]; uint8_t *data; uint64_t size, room; } files[8];
static int fail_every, locked;  /* one read of so many fails; the card can't be written */
static long asked, silent_at = -1; /* so many times something was wanted from the storage; that one time it does not answer */
static uint64_t room = 1u << 30; /* so many bytes can still be written */
static long cut_at = -1, writes; /* the power goes at this write */
static jmp_buf off;
static unsigned long reads;
char file_dir[256] = "/Books", file_name[256] = "book.epub";

static struct file *file_called(const char *name, int make)
{
	struct file *none = 0;
	for (struct file *f = files; f < files + 8; f++)
		if (*f->name && !strcmp(f->name, name)) return f;
		else if (!*f->name && !none) none = f;
	if (!make || !none) return 0;
	snprintf(none->name, sizeof(none->name), "%s", name);
	none->size = 0;
	return none;
}
static struct file *of(FIL *f) { return &files[f->obj.sclust]; }
static int answers(void) { return asked++ != silent_at && (!fail_every || rand() % fail_every); }
int can_write(int store) { return store || !locked; }
int store_of(const char *path) { return path[0] == '1' && path[1] == ':'; }
void path_join(char *o, const char *d, const char *n) { sprintf(o, "%s/%s", d, n); }
FRESULT f_open(FIL *f, const char *p, BYTE how)
{
	struct file *is = file_called(p, how & (FA_CREATE_ALWAYS | FA_OPEN_ALWAYS));
	if (how & FA_WRITE && locked && !store_of(p)) return FR_WRITE_PROTECTED;
	if (!answers()) return FR_DISK_ERR;
	if (!is) return FR_NO_FILE;
	memset(f, 0, sizeof(*f));
	f->obj.fs = (void *)files;
	f->obj.sclust = (DWORD)(is - files);
	if (how & FA_CREATE_ALWAYS) is->size = 0;
	f->obj.objsize = is->size;
	return FR_OK;
}
FRESULT f_close(FIL *f) { f->obj.fs = 0; return FR_OK; }
FRESULT f_sync(FIL *f) { (void)f; return answers() ? FR_OK : FR_DISK_ERR; }
FRESULT f_mkdir(const char *p) { (void)p; return FR_OK; }
FRESULT f_unlink(const char *p) { struct file *f = file_called(p, 0); if (f) f->name[0] = 0; return FR_OK; }
FRESULT f_lseek(FIL *f, FSIZE_t to) { sim_must(!!f->obj.fs, "a file that is not open"); f->fptr = to > f->obj.objsize ? f->obj.objsize : to; return FR_OK; }
FRESULT f_read(FIL *f, void *b, UINT n, UINT *br)
{
	sim_must(!!f->obj.fs, "a file that is not open");
	uint64_t rest = f->obj.objsize - f->fptr;
	reads++;
	turns_read((uint64_t)f->obj.sclust << 40 | f->fptr, n);
	*br = 0;
	if (!answers()) return FR_DISK_ERR;
	n = n > rest ? (UINT)rest : n;
	memcpy(b, of(f)->data + f->fptr, n);
	f->fptr += *br = n;
	return FR_OK;
}
FRESULT f_write(FIL *f, const void *b, UINT n, UINT *bw)
{
	struct file *is = of(f);
	sim_must(!!f->obj.fs, "a file that is not open");
	*bw = 0;
	if (writes++ == cut_at) longjmp(off, 1);
	waited_us += 1000 + n / 4;
	if (!answers()) return FR_DISK_ERR;
	if (f->fptr + n > is->size && f->fptr + n - is->size > room) n = 0;
	if (f->fptr + n > is->room) is->data = realloc(is->data, is->room = (f->fptr + n) * 2);
	memcpy(is->data + f->fptr, b, n);
	f->fptr += *bw = n;
	if (f->fptr > is->size) room -= f->fptr - is->size, is->size = f->obj.objsize = f->fptr;
	return FR_OK;
}

/* ---------- the system ---------- */

struct settings set = { .backlight = 7 };
int stores = 3;
static uint16_t panel[LCD_H][LCD_W];
void lcd_blit(int x, int y, int w, int h, const uint16_t *p) { for (int j = 0; j < h; j++) memcpy(&panel[y + j][x], p + j * w, (size_t)w * 2); }
int nand_system(uint32_t sector, uint32_t count, void *buf) { (void)sector; (void)count; (void)buf; return -1; } /* no letters but ours */
volatile uint32_t *sim_reg(uint32_t a) { static uint32_t r; (void)a; return &r; }
void sim_note(const char *t) { (void)t; }
int bt_state;
uint8_t alarm_near;
int ui_told(void) { return 0; }
uint32_t clock_ms(void) { return (uint32_t)(time_us() / 1000); }
void wdt_feed(void) { turns_feed(); }
int same_name(const char *a, const char *b) { return !strcasecmp(a, b); }
int hex_digit(int c) { return c >= '0' && c <= '9' ? c - '0' : (c | 32) >= 'a' && (c | 32) <= 'f' ? (c | 32) - 'a' + 10 : -1; }
void pretty_name(char *o, int cap, const char *n) { const char *dot = strrchr(n, '.'); while (--cap && *n && n != dot) *o++ = *n++; *o = 0; }
int put_utf8(char *d, int n, int cap, uint32_t c) /* as in tags.c */
{
	int more = c < 0x80 ? 0 : c < 0x800 ? 1 : c < 0x10000 ? 2 : 3;
	if (c < 0x20) c = ' ';
	if (n + more + 1 >= cap) return n;
	d[n++] = (char)(more ? 0xff00 >> (more + 1) | c >> (6 * more) : c);
	while (more--) d[n++] = (char)(0x80 | (c >> (6 * more) & 63));
	return n;
}

/* What only the page of the program needs: it is not drawn here */
uint16_t app_next;
uint8_t app_busy;
volatile uint32_t key_inject;
uint8_t ringing;
void app_song(int on) { (void)on; }
void app_draw(int y, int h) { (void)y, (void)h; }
const char *own_file(const char *name) { return name; }
const char *no_save(const char *path) { return path; }
uint32_t cycles(void) { return (uint32_t)(time_us() * 96); }
void player_fill(void) {}

/* Nothing sounds, or the radio */
struct song song;
FIL song_file;
uint8_t song_in[INBUF + AFTER], more_buf[MORE_BUF + sizeof(song_wide)], codec_place[CODEC_PLACE];
uint32_t codec_mem[CODEC_MEM / 4], codec_more[CODEC_MORE / 4];
int on_air, tape_on, np_paused, cut_song;
static uint8_t the_rest[CODEC_PLACE]; /* the decoders' place, but for the first part: the code is there on the player */
static void noise(void *at, size_t n) { for (uint8_t *p = at; n--;) *p++ = (uint8_t)rand(); }
static void memory_begins(void)
{
	memset(&m, 0xa5, sizeof(m)); /* on the player this begins with zeros, but nothing may depend on that */
	on_air = getenv("RADIO") != 0;
	noise(song_in, sizeof(song_in)), noise(more_buf, sizeof(more_buf)), noise(codec_place, sizeof(codec_place));
	noise(codec_mem, sizeof(codec_mem)), noise(codec_more, sizeof(codec_more));
	memcpy(the_rest, codec_place, sizeof(the_rest));
}
static void memory_ends(void)
{
	uint32_t from = getenv("RADIO") ? 0 : RADIO_PLACE;
	if (memcmp(the_rest + from, codec_place + from, sizeof(the_rest) - from)) failed_test("something is written where the program's own code is, or the radio's");
}
void codec_lend(void) { if (song_file.obj.fs || on_air || tape_on) failed_test("the decoder's place is in use"); }

/* ---------- the work ---------- */

static struct file *book(void)
{
	char path[600];
	path_join(path, file_dir, file_name);
	return file_called(path, 1);
}
static void read_book(const char *name)
{
	FILE *f = fopen(name, "rb");
	struct file *b = book();
	if (!f) { printf("cannot read %s\n", name); exit(2); }
	fseek(f, 0, SEEK_END);
	b->size = (uint64_t)ftell(f);
	rewind(f);
	if (b->room < b->size) b->data = realloc(b->data, b->room = b->size);
	if (fread(b->data, 1, b->size, f) != b->size) exit(2);
	fclose(f);
}

/* From the beginning to the end, or up to a stage. chance: once in so many steps something happens */
static uint64_t most; /* the longest step, in microseconds */
static int goes_on(int stop, int chance)
{
	static const char *const stages[] = { "memory", "list", "paper", "first", "main", "locks", "package", "find", "files", "new list", "old list", "page begins", "page", "room", "gather", "contents",
		"heads", "own lists", "ranks", "write", "done" };
	int log = getenv("LOG") != 0, stage = -1, r;
	uint64_t t = time_us(), t0 = t;
	most = 0;
	tries = 0;
	part_in = 0;
	memory_begins();
	begin();
	while ((r = step())) {
		uint64_t now = time_us();
		if (now - t > most) most = now - t;
		t = now;
		if (log && job.stage != stage && job.stage != PAGE_BEGINS && job.stage != PAGE_READ) printf("%8.1f ms %s\n", (double)(t - t0) / 1000, stages[stage = job.stage]);
		if (job.stage == stop) break;
		int w = so_far();
		sim_must(w >= 0 && w <= LINE_W, "it is farther than it can be");
		if (!chance || rand() % chance) continue;
		if (rand() & 1) { /* Back */
			close_all(0);
			memory_ends();
			return -1;
		}
		song.failed = 0; /* a song has begun, and is over again */
		noise(more_buf, sizeof(more_buf)), noise(codec_mem, sizeof(codec_mem));
	}
	if (log) printf("%8.1f ms in all, %lu reads, %ld writes, longest step %.1f ms\n", (double)(time_us() - t0) / 1000, reads, writes, (double)most / 1000);
	memory_ends();
	return job.why;
}

static const char *text_name(void) { static char p[BOOK_PATH]; text_path(p); return p; }

/* Is there a text that looks whole? */
static struct file *whole_text(void)
{
	struct file *f = file_called(text_name(), 0);
	struct made_from end;
	if (!f || f->size < sizeof(end)) return 0;
	memcpy(&end, f->data + f->size - sizeof(end), sizeof(end));
	return !memcmp(end.mark, MADE_MARK, 4) && end.length == f->size - sizeof(end) ? f : 0;
}

static void draft_out(void)
{
	static struct sight v;
	job.stage = PAGE_READ;
	for (uint32_t at = 0; at < job.draft_at;) {
		if (at == job.pages_at && job.pages_at < job.lists_at) { at = job.lists_at; printf("-- contents\n"); continue; }
		if (at == job.pieces_at) printf("-- pages\n");
		const struct piece *p = piece(&v, at);
		if (failed) { printf("the draft cannot be read at %u\n", at); return; }
		printf("%u %c%d %08x ", at, p->kind, p->level, p->sum);
		for (const char *s = p->text; s < p->text + p->bytes; s++)
			if (*s == MARK) printf("{%.7s:", s + 1), s += MARK_BYTES - 1;
			else if (*s == MARK_END) printf("}");
			else if (*s == CELL) printf(" | ");
			else if (*s == '\n') printf("\\n");
			else putchar(*s);
		printf("\n");
		at = after(at, p);
	}
}

static __attribute__((noinline)) uint32_t sum_of_file(const struct file *f)
{
	uint32_t h = 1;
	for (uint64_t i = 0; f && i < f->size; i++) h = (h ^ f->data[i]) * 16777619;
	return h;
}

static struct file *left(const char *end)
{
	for (struct file *f = files; f < files + 8; f++)
		if (strlen(f->name) > strlen(end) && !strcmp(f->name + strlen(f->name) - strlen(end), end)) return f;
	return 0;
}

static int fuzz(int rounds, unsigned seed, int n, char **v)
{
	static const char *const why[] = { "whole", "damaged", "locked", "no room", "nowhere to write", "can't be read", "too large", "memory taken", "no text" };
	int count[10] = { 0 };
	uint64_t longest = 0;
	for (int i = 0; i < rounds; i++, seed++) {
		srand(seed);
		if (getenv("SHOW")) printf("%u %s\n", seed, v[(unsigned)rand() % (unsigned)n]), fflush(stdout), srand(seed);
		read_book(v[(unsigned)rand() % (unsigned)n]);
		struct file *b = book();
		int kind = rand() % 8, hits = 1 << rand() % 8;
		uint64_t end = b->size < 70000 ? 0 : b->size - 70000; /* its list of files is there */
		for (int k = 0; k < hits && kind && b->size; k++) {
			uint64_t at = kind & 1 ? (uint64_t)rand() * 77 % b->size : end + (uint64_t)rand() % (b->size - end);
			if (kind < 6) b->data[at] = rand() & 1 ? (uint8_t)rand() : b->data[at] ^ (uint8_t)(1 << rand() % 8);
			else if (kind == 6 && !k) b->size = at;
			else if (kind == 7) {
				uint64_t from = (uint64_t)rand() * 7 % b->size, most = b->size - (from > at ? from : at);
				memmove(b->data + at, b->data + from, 1 + (size_t)rand() % (most > 64 ? 64 : most) / 2);
			}
		}
		fail_every = rand() % 4 ? 0 : 20 + rand() % 3000;
		room = rand() % 5 ? 1u << 30 : (uint64_t)rand() % 3000000;
		locked = !(rand() % 6);
		uint64_t t = time_us();
		int r = goes_on(-1, rand() % 4 ? 0 : 1 + rand() % 3000);
		if (time_us() - t > 1200000000u) printf("%u takes %.0f s\n", seed, (double)(time_us() - t) / 1e6);
		longest = most > longest ? most : longest;
		fail_every = 0;
		if (left(".TMP")) printf("%u\n", seed), failed_test("the draft stays there");
		if (!r != !!left(MADE_END)) printf("%u: %d\n", seed, r), failed_test(r ? "something stays of a text" : "no text");
		if (!r && !whole_text()) printf("%u\n", seed), failed_test("a text that does not look whole");
		if (left(MADE_END)) left(MADE_END)->name[0] = 0;
		count[r < 0 ? 9 : r]++;
	}
	for (int i = 0; i < 9; i++) if (count[i]) printf("%d %s, ", count[i], why[i]);
	printf("%d left; the longest step %.0f ms\n", count[9], (double)longest / 1000);
	return 0;
}

static int power(const char *name)
{
	static volatile long at;
	read_book(name);
	writes = 0;
	if (goes_on(-1, 0)) return printf("%s: no text\n", name), 1;
	uint32_t sum = sum_of_file(whole_text());
	long all = writes, each = all / 150 + 1;
	left(MADE_END)->name[0] = 0;
	for (at = 0; at < all; at += at + 6 > all || at < 6 ? 1 : each) { /* the first and the last ones, and some between them */
		writes = 0;
		cut_at = at;
		if (!setjmp(off)) goes_on(-1, 0);
		else if (whole_text()) failed_test("a text that is not whole looks as if it were");
		cut_at = -1;
		opened = 0;
		at_work = 0;
		if (goes_on(-1, 0) || sum_of_file(whole_text()) != sum || left(".TMP")) failed_test("after a loss of power it does not become the same text");
		if (at % 3) left(MADE_END)->name[0] = 0; /* or the old one is still there */
	}
	if (left(MADE_END)) left(MADE_END)->name[0] = 0;
	printf("%s: %ld writes, a loss of power does no harm\n", name, all);
	return 0;
}

/* Once the storage does not answer: that is no fault of the book, and the text becomes the same. SEED= chooses the times */
static int silence(const char *name)
{
	read_book(name);
	asked = 0;
	if (goes_on(-1, 0)) return printf("%s: no text\n", name), 1;
	uint32_t sum = sum_of_file(whole_text());
	long all = asked, each = getenv("EVERY") ? 1 : all / 50 + 1;
	srand(getenv("SEED") ? (unsigned)atoi(getenv("SEED")) : 1);
	for (long at = 0; at < all; at += at + 6 > all || at < 6 ? 1 : 1 + rand() % (2 * each - 1)) {
		left(MADE_END)->name[0] = 0;
		asked = 0;
		silent_at = at;
		int why = goes_on(-1, 0);
		silent_at = -1;
		if (why) return printf("%s: time %ld of %ld the storage does not answer, and that is why there is no text: %d\n", name, at, all, why), 1;
		if (sum_of_file(whole_text()) != sum || left(".TMP")) printf("%s: time %ld of %ld\n", name, at, all), failed_test("after a moment without an answer it is another text");
	}
	left(MADE_END)->name[0] = 0;
	printf("%s: asked %ld times, a moment without an answer does no harm\n", name, all);
	return 0;
}

int main(int n, char **v)
{
	static const char *const why[] = { "", "damaged", "locked", "no room", "nowhere to write", "it can't be read", "too large", "the memory is in use", "only pictures" };
	if (n < 3) return printf("see the first lines of epub.c\n"), 2;
	limit(3600, SIG_DFL);
	if (getenv("NAME")) snprintf(file_name, sizeof(file_name), "%s", getenv("NAME"));
	if (!strcmp(v[1], "fuzz") && n > 4) return fuzz(atoi(v[2]), (unsigned)atoi(v[3]), n - 4, v + 4);
	if (!strcmp(v[1], "power")) {
		int r = 0;
		for (int i = 2; i < n; i++) r |= power(v[i]) || silence(v[i]);
		return r;
	}
	read_book(v[2]);
	if (!strcmp(v[1], "draft")) {
		goes_on(ROOM, 0);
		draft_out();
		return 0;
	}
	if (!strcmp(v[1], "make")) {
		if (goes_on(-1, 0)) return printf("no text: %s\n", why[job.why]), 1;
		struct file *f = whole_text();
		if (!f) failed_test("the text is not whole");
		if (n > 3) {
			FILE *out_ = fopen(v[3], "wb");
			fwrite(f->data, 1, f->size - sizeof(struct made_from), out_);
			fclose(out_);
		}
		return 0;
	}
	return 2;
}
