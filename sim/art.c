/* What makes covers (covers.c and the parts of coverart.h) alone, with memory checks on: the storage, the clock and what else it needs
 * of the system are here. IMAGE is an empty file system; it is not changed. The files, NAME=FILE, are put into the folder "A" in
 * /Music, or with a folder in front of the name (B/song.mp3) into another one.
 *   art IMAGE show OUT.ppm SIZE NAME=FILE...        the cover of A, SIZE 48 or 96; with SONG also 72
 *   art IMAGE damage ROUNDS SEED SIZE NAME=FILE...  each round one of the files is there alone, and damaged; reads fail now and then
 *   art IMAGE keep ROUNDS SEED SIZE NAME=FILE...    the covers of all folders are made and kept in their file; each round that is
 *                                                   damaged, or a write fails: what is shown stays the same
 * PHOTOS=1: they are folders of photos. SONG=NAME: the cover for that song of A. DRAWN=N: about every Nth time somebody draws in
 * between; SONGS=N: a song begins. SEED=N: another garbage in memory. SAY=1: also how it was found, and how long that took. KEEP=FILE: the damaged file.
 * art_test.py makes the files. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <sys/time.h>
#include <signal.h>
#include "coverart.h"
#include "library.h"
#include "keys.h"
#include "style.h"
#include "settings.h"
#include "app.h"
#include "gfx.h"
#include "player.h"
#include "lcd.h"
#include "diskio.h"
#include "codec.h"
#include "radio.h"
#include "chime.h"
#include "crash.h"
#include "limit.h"

const char *__ubsan_default_options(void) { return "halt_on_error=1"; } /* what C leaves undefined is a failure, too */
uint16_t strip[STRIP_H * LCD_W];
FILINFO fno;
static uint8_t *disk;
static void note_before(uint32_t s, uint32_t n);
static uint32_t disk_n;
static uint64_t now_us, fed;
static unsigned reads, sectors, fail_every, write_fails, draw_every;

static void failed_test(const char *what)
{
	printf("FAILED: %s\n", what);
	fflush(stdout);
	abort();
}
uint32_t cycles(void) { return (uint32_t)(now_us * 96); }
uint32_t clock_ms(void) { return (uint32_t)(now_us / 1000); }
static void busy(void) { if (now_us - fed > 20000) failed_test("the watchdog is not fed"); }
void sim_work(unsigned us) { now_us += us; busy(); }
void wdt_feed(void) { busy(); fed = now_us; }
void __sanitizer_cov_trace_pc(void) { } /* counts in sim.c */
void player_fill(void) { wdt_feed(); now_us += 5; }
void wait_sign(void) { }
void player_turn(void) { player_fill(); }
void (*fill_also)(void);
int (*disk_watch)(const void *from, uint32_t sector);
const struct font f_body;
int g_width(const struct font *f, const char *s) { (void)f; return 6 * (int)strlen(s); }
int player_supported(const char *n) { const char *e = strrchr(n, '.'); return e && strcasecmp(e, ".jpg") && strcasecmp(e, ".bmp") && strcasecmp(e, ".png"); }

static int ready = 1; /* as in diskio.c: after an error the card is started anew, and open files are lost */
DSTATUS disk_status(BYTE d) { return d || !ready ? STA_NOINIT : 0; }
DSTATUS disk_initialize(BYTE d) { ready = 1; return disk_status(d); }
DRESULT disk_read(BYTE d, BYTE *b, LBA_t s, UINT n)
{
	(void)d;
	reads++;
	sectors += n;
	fed = now_us += 1000 + n * 60;
	if (s + n > disk_n) return RES_PARERR;
	if (fail_every && !(rand() % (int)fail_every)) return ready = 0, RES_ERROR;
	memcpy(b, disk + s * 512, n * 512);
	return RES_OK;
}
DRESULT disk_write(BYTE d, const BYTE *b, LBA_t s, UINT n)
{
	(void)d;
	fed = now_us += 2000 + n * 100;
	if (s + n > disk_n) return RES_PARERR;
	note_before((uint32_t)s, n);
	if (write_fails && !--write_fails) {                /* the card has been pulled out: only the first of them have arrived */
		memcpy(disk + s * 512, b, (size_t)rand() % (n + 1) * 512);
		write_fails = 1;
		ready = 0;
		return RES_ERROR;
	}
	memcpy(disk + s * 512, b, n * 512);
	return RES_OK;
}

/* the disk as it was at the first undo_all(): what was in the sectors before they were written */
static struct before { uint32_t at; uint8_t was[512]; } *before;
static uint32_t befores;
static uint8_t *touched;
static void note_before(uint32_t s, uint32_t n)
{
	for (; touched && n--; s++) {
		if (touched[s]) continue;
		touched[s] = 1;
		if (!(befores & 255)) before = realloc(before, (befores + 256) * sizeof(*before));
		before[befores].at = s;
		memcpy(before[befores++].was, disk + s * 512ul, 512);
	}
}
static void undo_all(void)
{
	if (!touched) touched = calloc(disk_n, 1);
	while (befores) {
		struct before *b = &before[--befores];
		memcpy(disk + b->at * 512ul, b->was, 512);
		touched[b->at] = 0;
	}
}
DRESULT disk_ioctl(BYTE d, BYTE cmd, void *b)
{
	(void)d;
	if (cmd == GET_SECTOR_SIZE) *(WORD *)b = 512;
	if (cmd == GET_SECTOR_COUNT) *(LBA_t *)b = disk_n;
	return RES_OK;
}
DWORD get_fattime(void) { return 40u << 25 | 1 << 21 | 1 << 16; }
DRESULT sim_read(BYTE d, BYTE *to, LBA_t at, UINT n) { return disk_read(d, to, at, n); } /* what fs.o calls (window.c) */
DRESULT sim_write(BYTE d, const BYTE *from, LBA_t at, UINT n) { return disk_write(d, from, at, n); }
int sim_code(void) { return 1; }
int sim_over(int result) { return result; }

/* the rest of the system */
static const char *folder[64];  /* what is on show */
int ntiles, browse;
uint32_t folder_rev = 1, store_rev = 1;
char play_dir[256] = "/Music/A";
volatile uint32_t key_inject;
int sim_covers;
const struct app *app;
uint8_t app_under;
int keys_lock;
uint8_t keys_again;
int keys_poll(void) { return 0; }
int ladder_key(void) { return 0; }
volatile uint32_t *sim_reg(uint32_t a) { static uint32_t r; (void)a; return &r; }
void wall_back(void) { cover_part = 0; }
int save_later(void) { return 0; }
int sounding(void) { return 0; }
int ent_kind(int i) { return folder[i] ? K_DIR : K_REC; }
const char *ent_name(int i) { return folder[i] ? folder[i] : "Memos"; }
const char *ent_dir(int i) { (void)i; return "/Music"; }
char cwd[256];
int stores = 1 << CARD;
int at_top(void) { return 1; }
const char *source(int kind, int s) { (void)kind; return s ? "/" : "/Photos"; }
static uint32_t spare[1800];
void *lists_spare(uint32_t n) { return n <= sizeof(spare) ? (char *)spare + sizeof(spare) - n : 0; }
uint16_t g_mix(uint16_t a, uint16_t b, int k) { return k > 8 ? b : a; }
int g_x0, g_x1 = LCD_W;
uint16_t *g_line(int y) { (void)y; return 0; }
int g_corner(int r, int dx, int dy) { (void)r; (void)dx; (void)dy; return 16; }
void num_str(char *b, uint32_t v) { sprintf(b, "%u", v); }

/* the memory of the sound: nobody else needs it while nothing sounds */
FIL song_file;
uint8_t song_in[INBUF + AFTER], shared_buf[SHARED_BUF] __attribute__((aligned(4))), more_buf[MORE_BUF + sizeof(song_wide)] __attribute__((aligned(4)));
uint32_t codec_mem[CODEC_MEM / 4], codec_more[CODEC_MORE / 4];
int radio_state, chime_n = -1;
uint32_t hand_t;

/* as in library.c */
static int has_file;
const char *own_file(const char *n) { return has_file ? n : 0; }
int store_of(const char *path) { return path[0] == '1' ? OWN : CARD; }
int can_write(int store) { (void)store; return 1; }
struct record sim_last;
int name_cmp(const char *a, const char *b) { return strcasecmp(a, b); }
int same_name(const char *a, const char *b) { return !strcasecmp(a, b); }
uint32_t name_sum(const char *s, int bits) { uint32_t h = 2166136261u; (void)bits; while (*s) h = (h ^ (uint8_t)*s++) * 16777619u; return h; }
int is_kind(int kind, const char *n) { return (kind == PHOTOS) != player_supported(n); }
int upper(int c) { return c >= 'a' && c <= 'z' ? c - 32 : c; }

/* A part that is loaded finds anything but its own variables. */
#define VARS(n) extern char __start_vars##n[], __stop_vars##n[];
VARS(_covers) VARS(_find) VARS(_jpeg) VARS(_more) VARS(_keep) VARS(_png)
__attribute__((no_sanitize("address"))) static void garbage(char *from, char *to) { while (from < to) *from++ = (char)rand(); }
static unsigned was, loads;
const struct cover_part *sim_cover(int which)
{
	static const struct cover_part *const parts[COVER_PARTS + 1] = { 0, &cover_find, &cover_jpeg, &cover_more, &cover_keep, &cover_png, 0 }; /* no films here */
	if (which == FIND) garbage(__start_vars_find, __stop_vars_find);
	if (which == JPEG) garbage(__start_vars_jpeg, __stop_vars_jpeg);
	if (which == MORE) garbage(__start_vars_more, __stop_vars_more);
	if (which == KEEP) garbage(__start_vars_keep, __stop_vars_keep);
	if (which == PNG) garbage(__start_vars_png, __stop_vars_png);
	was |= 1u << which;
	loads++;
	now_us += 5000;
	wdt_feed();
	return parts[which];
}

/* the wallpaper was there again */
static void afresh(void)
{
	covers_drop();
	garbage(__start_vars_covers, __stop_vars_covers);
	was = loads = reads = sectors = 0;
}

/* Now and then a song begins or ends. Meanwhile the memory of the sound is its own, and afterwards there is anything in it. */
static unsigned song_every;
static uint32_t of_the_song(void)
{
	uint32_t sum = 0;
	const struct { const void *at; size_t n; } all[] = { { codec_mem, sizeof(codec_mem) }, { codec_more, sizeof(codec_more) }, { shared_buf, sizeof(shared_buf) },
		{ more_buf, sizeof(more_buf) }, { song_in, sizeof(song_in) }, { &song_file, sizeof(song_file) } };
	for (int i = 0; i < 6; i++)
		for (size_t k = 0; k < all[i].n; k++) sum = (sum ^ ((const uint8_t *)all[i].at)[k]) * 16777619u;
	return sum;
}
static void songs(void)
{
	static uint32_t sum;
	static FATFS fs;
	if (song_file.obj.fs) {
		if (of_the_song() != sum) failed_test("somebody has written into the memory of the sound");
		if (!(rand() % 8)) song_file.obj.fs = 0, sim_covers = 1; /* once more, then */
	} else if (song_every && !(rand() % (int)song_every)) {
		garbage((char *)codec_mem, (char *)codec_mem + sizeof(codec_mem));
		garbage((char *)codec_more, (char *)codec_more + sizeof(codec_more));
		garbage((char *)shared_buf, (char *)shared_buf + sizeof(shared_buf));
		garbage((char *)more_buf, (char *)more_buf + sizeof(more_buf));
		garbage((char *)song_in, (char *)song_in + sizeof(song_in));
		song_file.obj.fs = &fs;
		song_file.fptr = (FSIZE_t)rand();
		sum = of_the_song();
	}
}

static void draws(void) { garbage((char *)strip, (char *)strip + 2 + rand() % (int)(sizeof(strip) - 2)); }

/* until all is there, and (all) in the file, too */
static void stuck(int s) { (void)s; failed_test("it does nothing any more"); }
static void run(int top, int all)
{
	signal(SIGVTALRM, stuck);
	setitimer(ITIMER_VIRTUAL, &(struct itimerval){ .it_value.tv_sec = 30 }, 0); /* its own time: the computer may be busy */
	uint64_t begin = now_us;
	sim_covers = 1;
	for (int idle = 0; idle < (all ? 200 : 1);) {
		uint64_t t = now_us;
		cover_step(top);
		wdt_feed();
		if (now_us - t > (cover_part == KEEP ? 200000 : 70000) && !fail_every) { /* FatFs looks for free room, sector by sector */
			printf("part %d, %llu us; ", cover_part, (unsigned long long)(now_us - t));
			failed_test("one step takes too long");
		}
		if (draw_every && !(rand() % (int)draw_every)) draws();
		songs();
		if (now_us - begin > 400000000) failed_test("it never ends");
		idle = sim_covers || covers.job || song_file.obj.fs ? 0 : idle + 1;
	}
	if (getenv("SAY"))
		printf("%s: %s, picture %x, %llu ms, %u reads, %u sectors, %u loads\n", cover_there(top) ? "there" : covers.slot[top % CSLOTS].is == COVER_NONE ? "nothing" : "reading",
			was & 1 << JPEG ? "JPEG" : was & 1 << MORE ? "BMP" : was & 1 << PNG ? "PNG" : "none", covers.slot[top % CSLOTS].nth, (unsigned long long)(now_us - begin) / 1000, reads, sectors, loads);
}

static int state(int i) { return covers.slot[i % CSLOTS].entry == i + 1 ? covers.slot[i % CSLOTS].is : COVER_READING; }

static void show(const char *out, int size, int top)
{
	FILE *f = fopen(out, "wb");
	fprintf(f, "P6 %d %d 255\n", size, size);
	for (int y = 0; y < size; y++)
		for (int x = 0; x < size; x++) {
			const struct block *k = &cover_blocks[top % CSLOTS * SMALL_BLOCKS + y / 4 * (size / 4) + x / 4];
			uint64_t mix = 0;
			memcpy(&mix, k->mix, 6);
			int m = (int)cover_mix(mix >> (3 * (y % 4 * 4 + x % 4)) & 7);
			int a[3] = { k->a >> 11, k->a >> 5 & 63, k->a & 31 }, b[3] = { k->b >> 11, k->b >> 5 & 63, k->b & 31 };
			for (int c = 0; c < 3; c++)
				fputc((int)((a[c] * (16 - m) + b[c] * m) * 255.f / 16 / (c == 1 ? 63 : 31) + .5f), f);
		}
	fclose(f);
}

static struct { const char *name; uint8_t *data; size_t n; } file[64];
static int files;

static void put(int i, const uint8_t *data, size_t n)
{
	static FIL f;
	char path[600];
	UINT bw = 0;
	const char *name = file[i].name;
	snprintf(path, sizeof(path), "/Music/%s%s", strchr(name, '/') ? "" : "A/", name);
	for (char *p = path + 7; (p = strchr(p, '/')); *p++ = '/') {
		*p = 0;
		f_mkdir(path);
	}
	if (f_open(&f, path, FA_WRITE | FA_CREATE_ALWAYS) != FR_OK || f_write(&f, data, (UINT)n, &bw) != FR_OK || bw != n || f_close(&f) != FR_OK)
		failed_test("the file cannot be written");
}

/* one of many ways to spoil a file */
static size_t spoil(uint8_t *d, size_t n)
{
	size_t head = n < 2000 ? n : 2000;
	for (int times = 1 + rand() % 4; times-- && n; ) {
		size_t at = (size_t)rand() % (rand() % 3 ? head : n), len = 1 + (size_t)rand() % (rand() % 4 ? 8 : 600);
		len = len < n - at ? len : n - at;
		switch (rand() % 8) {
		case 0: n = (size_t)rand() % n; head = head < n ? head : n; break;             /* broken off */
		case 1: memset(d + at, rand() % 2 ? 0 : 0xff, len); break;
		case 2: memmove(d + at, d + (size_t)rand() % (n - len + 1), len); break;        /* a piece of it again */
		case 3: for (size_t i = 0; i < len; i++) d[at + i] = (uint8_t)rand(); break;
		case 4: d[at] = (uint8_t)(rand() % 2 ? d[at] + 1 : d[at] - 1); break;
		case 5: d[at] ^= (uint8_t)(1 << rand() % 8); break;
		case 6: { static const uint8_t odd[] = { 0, 1, 0x7f, 0x80, 0xff, 0xfe }; for (size_t i = 0; i < len && i < 4; i++) d[at + i] = odd[rand() % 6]; break; }
		default: d[at] = (uint8_t)rand(); break;
		}
	}
	return n;
}

/* the folder A alone, or (half) beside another entry */
static void only_a(int half)
{
	folder[0] = "A";
	folder[1] = 0;
	ntiles = 1 + half;
}

static int damage(int rounds, int seed, int half)
{
	static FATFS *fs;
	unsigned there = 0;
	DWORD n;
	f_getfree("", &n, &fs);
	only_a(half);
	for (int round = 0; round < rounds; round++) {
		srand((unsigned)(seed + round));
		int i = rand() % files;
		uint8_t *d = malloc(file[i].n + 1);
		char path[600];
		memcpy(d, file[i].data, file[i].n);
		printf("%d %s\r", seed + round, file[i].name);
		size_t left = spoil(d, file[i].n);
		put(i, d, left);
		if (getenv("KEEP")) { FILE *f = fopen(getenv("KEEP"), "wb"); fwrite(d, 1, left, f); fclose(f); }
		draw_every = rand() % 2 ? 0 : 1 + (unsigned)rand() % 20;
		fail_every = rand() % 10 ? 0 : 5 + (unsigned)rand() % 300;
		song_every = rand() % 4 ? 0 : 5 + (unsigned)rand() % 100;
		afresh();
		run(0, 0);
		there += cover_there(0);
		fail_every = 0;
		f_mount(fs, "", 1);
		snprintf(path, sizeof(path), "/Music/A/%s", file[i].name);
		f_unlink(path);
		free(d);
	}
	printf("%d files, %u of them have a cover          \n", rounds, there);
	return 0;
}

/* The covers of all folders are looked at, four at a time; whether they are what they were the first time. */
static void look_at_all(int first)
{
	static struct { int is; struct block b[SMALL_BLOCKS]; } seen[64];
	for (int top = 0; top < ntiles; top += CSLOTS) {
		run(top, first);
		for (int i = top; i < ntiles && i < top + CSLOTS; i++) {
			const struct block *b = &cover_blocks[i % CSLOTS * SMALL_BLOCKS];
			int is = state(i);
			if (first) {
				seen[i].is = is;
				memcpy(seen[i].b, b, SMALL_BYTES);
			} else if (is != seen[i].is || (is == COVER_THERE && memcmp(seen[i].b, b, SMALL_BYTES))) {
				printf("entry %d: %d, was %d; ", i, is, seen[i].is);
				failed_test("another cover than before");
			}
		}
	}
}

static int keep(FATFS *fs, int rounds, int seed)
{
	static FIL f;
	static uint8_t sector[1536];
	unsigned made = 0, kept = 0;
	UINT br;
	for (int i = 0; i < files; i++) {
		size_t n = strcspn(file[i].name, "/");
		if (!ntiles || strlen(folder[ntiles - 1]) != n || memcmp(folder[ntiles - 1], file[i].name, n))
			folder[ntiles++] = strndup(file[i].name, n);
	}
	folder[ntiles++] = 0;
	has_file = 1;
	afresh();
	look_at_all(1);
	if (covers.open != 1) failed_test("there is no file of covers");
	undo_all();
	for (int round = 0; round < rounds; round++) {
		if (round % 8 == 7) undo_all(); /* what gets lost each time a card is pulled out would fill it */
		srand((unsigned)(seed + round));
		printf("%d\r", seed + round);
		write_fails = 0;
		f_mount(fs, "", 1);
		int how = rand() % 6;
		if (how < 3 && f_open(&f, COVER_FILE, FA_READ | FA_WRITE) == FR_OK) { /* another content, in the middle of which there is something */
			for (int times = 1 + rand() % 40; times--;) {
				uint32_t at = (uint32_t)rand() % (rand() % 2 ? SETS : (uint32_t)(f_size(&f) / 512 + 1)) * 512, from = (uint32_t)rand() % (uint32_t)(f_size(&f) / 512 + 1) * 512;
				f_lseek(&f, from);
				f_read(&f, sector, 512, &br);
				if (rand() % 2) sector[rand() % 512] ^= (uint8_t)(1 << rand() % 8);
				if (rand() % 4 == 0) garbage((char *)sector, (char *)sector + 512);
				f_lseek(&f, at);
				f_write(&f, sector, 512, &br);
			}
			if (rand() % 5 == 0) { f_lseek(&f, (FSIZE_t)rand() % (f_size(&f) + 1)); f_truncate(&f); }
			f_close(&f);
		} else if (how == 3) {
			f_unlink(COVER_FILE);
		}
		if (how >= 3) write_fails = 1 + (unsigned)rand() % (how == 3 ? 300 : 20);
		store_rev++;
		afresh();
		look_at_all(0);
		if (covers.locked) made++;
		kept += covers.open == 1;
		f_mount(fs, "", 1); /* all the songs are still there */
		write_fails = 0;
		for (int i = 0; i < files; i++) {
			char path[600];
			snprintf(path, sizeof(path), "/Music/%s", file[i].name);
			if (f_open(&f, path, FA_READ) != FR_OK || f_size(&f) != file[i].n) failed_test("a song is damaged");
			for (size_t at = 0; at < file[i].n; at += br)
				if (f_read(&f, sector, sizeof(sector), &br) != FR_OK || !br || memcmp(sector, file[i].data + at, br)) failed_test("a song is damaged");
		}
	}
	undo_all();
	free(before);
	free(touched);
	printf("%d times: the file was there after %u of them, and could not be written in %u\n", rounds, kept, made);
	return 0;
}

int main(int n, char **a)
{
	static FATFS fs;
	struct stat st;
	int show_it = n > 4 && !strcmp(a[2], "show"), first = show_it ? 5 : 6, fd = n >= first ? open(a[1], O_RDONLY) : -1;
	if (fd < 0 || fstat(fd, &st)) return 2;
	limit(600, SIG_DFL);
	disk = mmap(0, (size_t)st.st_size, PROT_READ | PROT_WRITE, MAP_PRIVATE, fd, 0);
	disk_n = (uint32_t)(st.st_size / 512);
	if (f_mount(&fs, "", 1) != FR_OK || (f_mkdir("/Music"), f_mkdir("/Music/A")) != FR_OK) return 2;
	for (int i = first; i < n && files < 64; i++) {
		char *is = strchr(a[i], '=');
		FILE *f = is ? fopen(is + 1, "rb") : 0;
		if (!f) return 2;
		*is = 0;
		fseek(f, 0, SEEK_END);
		file[files].name = a[i];
		file[files].n = (size_t)ftell(f);
		file[files].data = malloc(file[files].n + 1);
		rewind(f);
		if (fread(file[files].data, 1, file[files].n, f) != file[files].n) return 2;
		fclose(f);
		files++;
	}
	draw_every = getenv("DRAWN") ? (unsigned)atoi(getenv("DRAWN")) : 0;
	song_every = getenv("SONGS") ? (unsigned)atoi(getenv("SONGS")) : 0;
	browse = getenv("PHOTOS") ? PHOTOS : MUSIC;
	srand(getenv("SEED") ? (unsigned)atoi(getenv("SEED")) : 1);
	if (!strcmp(a[2], "damage")) return damage(atoi(a[3]), atoi(a[4]), atoi(a[5]) < 96);
	for (int i = 0; i < files; i++) put(i, file[i].data, file[i].n);
	f_mount(&fs, "", 1);
	if (!strcmp(a[2], "keep")) return keep(&fs, atoi(a[3]), atoi(a[4]));
	int size = atoi(a[4]), top = !getenv("SONG") ? 0 : size > SMALL ? COVER_LARGE : COVER_SONG;
	cover_of[0] = play_dir, cover_of[1] = getenv("SONG"), cover_at.w = (uint8_t)size;
	only_a(size < 96);
	afresh();
	run(top, 0);
	if (!cover_there(top)) return 11;
	show(a[3], size, top);
	return 0;
}
