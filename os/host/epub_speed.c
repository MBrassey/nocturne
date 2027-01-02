/* What making the text of an EPUB costs the player's processor (epubapp.c): the program on an emulated one that counts its instructions.
 *   make -C os epub-speed FILE=book.epub [TEXT=book.txt]      the text goes there, as sim/epub makes it, but for 16 bytes behind it
 *   make -C os arm-epub                    reads a draft made up here in any order: what sim/epub cannot see, as a computer counts bytes with 64 bits
 * On the player an instruction takes about two cycles, so 72 million of them are a second at 144 MHz, at which it works on this. What the storage needs
 * for itself is not in it: reads and writes are counted. sim/epub looks at everything else. */
#include "../src/epubapp.c"
#define failed test_failed /* epubapp.c has these, too */
#define say tells
#define end test_end
#include "arm.h"
#undef failed
#undef end

/* ---------- the time ---------- */

#define SYST ((volatile uint32_t *)0xe000e010)
static uint64_t ticks;
static uint32_t last, per_1000 = 1000; /* instructions for so many ticks */

/* in thousands. To be called at least every 16 million ticks */
static uint32_t thousands(void)
{
	uint32_t now_ = SYST[2];
	ticks += (last - now_) & 0xffffff;
	last = now_;
	return (uint32_t)(ticks * per_1000 / 1000000);
}
__attribute__((noinline)) static void two_million(void)
{
	uint32_t n = 1000000;
	__asm__ volatile("1: subs %0, #1\n bne 1b" : "+r"(n) : : "cc");
}
uint32_t cycles(void) { return thousands() * 2000; }
uint32_t clock_ms(void) { return thousands() / 72; }
void wdt_feed(void) { thousands(); }
void player_fill(void) {}

/* ---------- the system around it ---------- */

/* The book, the draft and the text. The draft has all of the large memory, 16 MB, and the other two are files of the computer: handle */
#define ALL_BYTES (16u << 20)
#define DRAFT ((uint8_t *)0x21000000)
static struct { uint32_t handle, size; } file[3];
static uint32_t reads, writes, bytes_in, bytes_out;
volatile uint32_t key_inject;
struct settings set;
struct song song;
FIL song_file;
uint8_t song_in[INBUF + AFTER], more_buf[MORE_BUF + sizeof(song_wide)], codec_place[CODEC_PLACE], app_busy, ringing;
uint32_t codec_mem[CODEC_MEM / 4], codec_more[CODEC_MORE / 4];
int on_air, tape_on, np_paused, cut_song, bt_state;
uint8_t alarm_near;
uint16_t app_next;
char file_dir[256] = "/Books", file_name[256] = "a.epub";
void codec_lend(void) {}
void app_song(int on) { (void)on; }
void app_draw(int y, int h) { gfx_paint(app_epub.scene, y, h); }
void lcd_blit(int x, int y, int w, int h, const uint16_t *p) { (void)x, (void)y, (void)w, (void)h, (void)p; }
int ui_told(void) { return 0; }
const char *own_file(const char *n) { return n; }
const char *no_save(const char *p) { return p; }
int store_of(const char *path) { (void)path; return CARD; }
int can_write(int s) { return s == CARD; }
int same_name(const char *a, const char *b) { return !strcmp(a, b); }
void pretty_name(char *o, int cap, const char *n) { (void)cap; strcpy(o, n); }
void path_join(char *o, const char *d, const char *n) { (void)d; strcpy(o, n); }
int hex_digit(int c) { return c >= '0' && c <= '9' ? c - '0' : (c | 32) >= 'a' && (c | 32) <= 'f' ? (c | 32) - 'a' + 10 : -1; }
int put_utf8(char *d, int n, int cap, uint32_t c) /* as in tags.c */
{
	int more = c < 0x80 ? 0 : c < 0x800 ? 1 : c < 0x10000 ? 2 : 3;
	if (n + more + 1 >= cap)
		return n;
	d[n++] = (char)(more ? 0xff00 >> (more + 1) | c >> (6 * more) : c);
	while (more--)
		d[n++] = (char)(0x80 | (c >> (6 * more) & 63));
	return n;
}
int nand_system(uint32_t at, uint32_t n, void *to) { (void)at, (void)n, (void)to; return -1; }
uint32_t load(const char *name, void *to, uint32_t room) { (void)name, (void)to; return room; } /* all parts are there */
uint32_t image_file(const char *name, uint32_t bytes) { (void)name, (void)bytes; return 0; } /* but no letters of other scripts, */
int image_read(uint32_t at, void *to, uint32_t n) { (void)at, (void)to, (void)n; return 0; }
const char *tr(const char *s) { return s; } /* and no languages */
char *tr_num(char *to, const char *text, uint32_t n)
{
	char was[TR_ROOM], *gap = strchr(strcpy(was, text), '_');
	*gap = 0;
	num_str(strcpy(to, was) + strlen(was), n);
	strcpy(to + strlen(to), gap + 1);
	return to + strlen(to);
}
FRESULT f_mkdir(const char *p) { (void)p; return FR_OK; }
FRESULT f_unlink(const char *p) { (void)p; return FR_OK; }
FRESULT f_close(FIL *f) { (void)f; return FR_OK; }
FRESULT f_sync(FIL *f) { (void)f; return FR_OK; }
FRESULT f_open(FIL *f, const char *p, BYTE m)
{
	(void)m;
	memset(f, 0, sizeof(*f));
	f->obj.sclust = *p != 'a' ? 1 : p[2] == 'A' ? 2 : 0; /* the draft, "a.A02", "a.epub" */
	f->obj.objsize = file[f->obj.sclust].size;
	return FR_OK;
}
FRESULT f_lseek(FIL *f, FSIZE_t to) { f->fptr = to; return FR_OK; }
FRESULT f_read(FIL *f, void *to, UINT n, UINT *got)
{
	uint32_t i = f->obj.sclust, left = file[i].size - (uint32_t)f->fptr;
	*got = n > left ? left : n;
	if (i == 1) {
		memcpy(to, DRAFT + (uint32_t)f->fptr, *got);
	} else {
		host(0x0a, (uint32_t[]){ file[i].handle, (uint32_t)f->fptr });
		*got -= host(6, (uint32_t[]){ file[i].handle, (uint32_t)to, *got });
	}
	f->fptr += *got;
	bytes_in += *got;
	reads++;
	return FR_OK;
}
FRESULT f_write(FIL *f, const void *from, UINT n, UINT *done)
{
	uint32_t i = f->obj.sclust;
	if (i == 1 && (uint32_t)f->fptr + n > ALL_BYTES) {
		*done = 0; /* no room */
		return FR_OK;
	}
	if (i == 1) {
		memcpy(DRAFT + (uint32_t)f->fptr, from, n);
	} else {
		host(0x0a, (uint32_t[]){ file[i].handle, (uint32_t)f->fptr });
		n -= host(5, (uint32_t[]){ file[i].handle, (uint32_t)from, n });
	}
	f->fptr += *done = n;
	bytes_out += n;
	writes++;
	if (f->fptr > file[i].size)
		file[i].size = (uint32_t)f->fptr;
	return FR_OK;
}

/* ---------- the figures ---------- */

static void figure(uint32_t v, const char *what)
{
	char b[12];
	int i = 11;
	b[i] = 0;
	do
		b[--i] = (char)('0' + v % 10);
	while (v /= 10);
	while (i)
		b[--i] = ' ';
	say(b);
	say(" ");
	say(what);
	say("\n");
}

/* ---------- the draft ---------- */

/* Pieces of any length, each read after each of those near it. Only so many bytes are in memory at a time, and those may begin right behind the piece */
static void views(void)
{
	static struct { uint32_t at, sum, bytes; } is[1000];
	static struct sight v;
	static const char nothing[600];
	uint32_t x = 1, looks = 0, wrong = 0;
	file[0].size = 1; /* an empty book is not begun */
	begin();
	failed = 0; /* nothing can be read of this one */
	job.stage = PAGE_READ;
	for (int i = 0; i < 1000; i++) {
		x = x * 1103515245 + 12345;
		is[i].at = job.draft_at;
		is[i].sum = x;
		is[i].bytes = x >> 30 ? 0 : (x >> 16) % sizeof(nothing);
		put_piece('p', 0, x, "", nothing, nothing + is[i].bytes);
	}
	for (int i = 0; i < 1000; i++)
		for (int k = i; k >= 0 && is[k].at + 2 * VIEW > is[i].at; k--)
			for (int back = 0; back < 2; back++, looks++) {
				int then = back ? k : i;
				piece(&v, is[back ? i : k].at);
				const struct piece *p = piece(&v, is[then].at);
				wrong += failed || p->kind != 'p' || p->sum != is[then].sum || p->bytes != is[then].bytes;
				failed = 0;
			}
	figure(looks, "pieces read");
	figure(wrong, "of them are not what was written");
	check(looks > 1000 && !wrong, "a piece of the draft is the same, whichever one was read before it");
	test_end("epub views");
}

static char line[512], *arg[4];
void main(void)
{
	static const char *const stages[] = { "memory", "list", "paper", "first", "main", "locks", "package", "find", "files", "new list", "old list", "page begins", "page", "room", "gather", "contents",
		"heads", "own lists", "ranks", "write", "done" };
	struct { char *at; uint32_t size; } args = { line, sizeof(line) };
	int n = 0;
	REG(0xe000ed88) |= 0xf << 20; /* the float unit */
	__asm__ volatile("dsb\n isb");
	SYST[1] = 0xffffff;
	SYST[0] = 5;
	last = SYST[2];
	uint32_t t0 = (thousands(), (uint32_t)ticks);
	two_million();
	t0 = (thousands(), (uint32_t)ticks) - t0;
	per_1000 = (uint32_t)(2000000ull * 1000 / t0);
	host(0x15, &args);
	for (char *s = line; *s && n < 4; n++) {
		arg[n] = s;
		while (*s && *s != ' ')
			s++;
		if (*s)
			*s++ = 0;
	}
	if (n < 2 || !strcmp(arg[1], "views"))
		views();
	static char name[512];
	if (n > 2)
		strcpy(name, arg[2]);
	else
		host(0x0d, (uint32_t[]){ (uint32_t)name, 0, sizeof(name) }); /* for a while */
	file[0].handle = (uint32_t)host(1, (uint32_t[]){ (uint32_t)arg[1], 1, strlen(arg[1]) });
	file[2].handle = (uint32_t)host(1, (uint32_t[]){ (uint32_t)name, 7, strlen(name) });
	if (file[0].handle == ~0u || file[2].handle == ~0u) {
		check(0, "there is such a file");
		test_end("epub_speed");
	}
	file[0].size = (uint32_t)host(0x0c, &file[0].handle);
	figure(file[0].size, "bytes");
	say("million instructions for:\n");
	uint32_t t = thousands(), from = t, longest = 0, stage = 99, there = 0;
	begin();
	for (int r = 1; r;) {
		uint32_t was = thousands(), in = job.stage;
		r = step();
		was = thousands() - was;
		if (was > longest) {
			longest = was;
			there = in;
		}
		uint32_t now_ = job.stage == PAGE_BEGINS ? PAGE_READ : job.stage;
		if (now_ != stage && r) {
			if (stage != 99 && thousands() - from > 999)
				figure((thousands() - from) / 1000, stages[stage]);
			from = thousands();
			stage = now_;
		}
	}
	figure((thousands() - t) / 1000, "million instructions in all");
	figure(longest, "thousand in the longest step, of this stage:");
	figure(there, stages[there]);
	figure(reads, "reads");
	figure(bytes_in, "bytes read");
	figure(writes, "writes");
	figure(bytes_out, "bytes written");
	figure(file[1].size, "bytes of the draft");
	figure(file[2].size, "bytes of the text");
	t = thousands();
	app_draw(SOLID_Y - SOLID_R - 2, 2 * SOLID_R + 4);
	figure(thousands() - t, "thousand for a picture of the solid");
	host(2, &file[2].handle);
	if (n < 3)
		host(0x0e, (uint32_t[]){ (uint32_t)name, strlen(name) });
	check(!job.why, "there is a text");
	test_end("epub_speed");
}
