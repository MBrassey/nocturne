/* What a photo costs the player's processor: the program Photos on an emulated one that counts its instructions.
 *   make -C os photo-speed FILE=photo.jpg [BESIDE=mp3]
 * On the player an instruction takes about two cycles (measured there with MP3 and AAC; 1.6 with FLAC), so 48 million of them are a
 * second at 96 MHz. What the storage and the display need for themselves is not in it. Its folder has twelve photos, all like this one: they are
 * shown one by one, and then beside each other. */
#include "../src/photos.c"
#define failed test_failed /* photos.c has these, too */
#define first test_first
#include "arm.h"
#undef failed
#undef first

/* ---------- the time ---------- */

#define SYST ((volatile uint32_t *)0xe000e010)
static uint64_t ticks; /* a large photo takes more than 32 bits of them */
static uint32_t last, per_1000 = 1000; /* instructions for so many ticks */

/* to be called at least every 16 million ticks */
static uint32_t instructions(void)
{
	uint32_t now_ = SYST[2];
	ticks += (last - now_) & 0xffffff;
	last = now_;
	return (uint32_t)(ticks * per_1000 / 1000);
}

__attribute__((noinline)) static void two_million(void)
{
	uint32_t n = 1000000;
	__asm__ volatile("1: subs %0, #1\n bne 1b" : "+r"(n) : : "cc");
}

uint32_t cycles(void) { return instructions() * 2; }
uint32_t clock_ms(void) { return instructions() / 48000; }
void wdt_feed(void) { instructions(); }
void player_fill(void) { instructions(); }
void delay(uint32_t ms) { (void)ms; }

/* ---------- the system around it ---------- */

#define ALL_OF_IT ((uint8_t *)0x21000000)
static uint32_t size, reads, blits, drawing;
volatile uint32_t key_inject;
struct settings set;
char file_dir[256], file_name[256] = "photo 5", cwd[256] = "/Photos";
FILINFO fno;
int bt_state, tape_on, stores = 3;
uint8_t alarm_near;
uint16_t app_next;
uint8_t app_page = PHOTO_OPEN, ringing;
uint32_t store_rev;
const char *source(int kind, int i) { (void)kind, (void)i; return cwd; }
int same_name(const char *a, const char *b) { return !strcmp(a, b); }
const char *folder_name(void) { return "Photos"; }
void scroll_bar(int at, int sight, int all) { (void)sight; g_rrect(LCD_W - 2, 21 + 100 * at / all, 2, 30, 1, T->dim); }
int ui_told(void) { return 0; }
static uint32_t pictures; /* of something that moves: between two looks at the buttons something has been sent */
int keys_poll(void)
{
	static uint32_t sent;
	pictures += blits != sent;
	sent = blits;
	return KEY_NONE;
}
void settings_save(void) {}
uint8_t next_value(int v, int n) { return (uint8_t)((v + 1) % n); }
void backlight_on(uint8_t level) { (void)level; }
void lcd_blit(int x, int y, int w, int h, const uint16_t *p) { (void)x, (void)y, (void)w, (void)h, (void)p; blits++; }
int keys_seek;
int next_entry(DIR *d, int kind)
{
	(void)kind;
	if (d->dptr >= 12)
		return 0;
	strcpy(fno.fname, "photo 1");
	fno.fname[6] = (char)('1' + d->dptr++);
	fno.fattrib = 0;
	return 1;
}
FRESULT f_goto(DIR *d, DWORD at) { d->dptr = at; return FR_OK; }
int f_found(DIR *d, FIL *f) { (void)d; memset(f, 0, sizeof(*f)); f->obj.objsize = size; return 1; }
DSTATUS disk_status(BYTE d) { (void)d; return 0; }
int upper(int c) { return c >= 'a' && c <= 'z' ? c - 32 : c; }
int name_cmp(const char *a, const char *b) { return strcmp(a, b); }
int store_of(const char *path) { (void)path; return CARD; }
void path_join(char *o, const char *d, const char *n) { (void)d, (void)n; *o = 0; }
void pretty_name(char *o, int cap, const char *n) { (void)cap; strcpy(o, n); }
int can_write(int s) { return s == CARD; }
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
FRESULT f_opendir(DIR *d, const char *p) { (void)p; memset(d, 0, sizeof(*d)); return FR_OK; }
FRESULT f_closedir(DIR *d) { (void)d; return FR_OK; }
FRESULT f_unlink(const char *p) { (void)p; return FR_OK; }
FRESULT f_close(FIL *f) { (void)f; return FR_OK; }
FRESULT f_mkdir(const char *p) { (void)p; return FR_OK; }
FRESULT f_write(FIL *f, const void *p, UINT n, UINT *done) { (void)f, (void)p; *done = n; return FR_OK; }
FRESULT f_open(FIL *f, const char *p, BYTE m) { (void)p, (void)m; memset(f, 0, sizeof(*f)); f->obj.objsize = size; return FR_OK; }
FRESULT f_lseek(FIL *f, FSIZE_t to) { f->fptr = to > size ? size : to; return FR_OK; }
FRESULT f_read(FIL *f, void *to, UINT n, UINT *got)
{
	uint32_t left = size - (uint32_t)f->fptr;
	*got = n > left ? left : n;
	memcpy(to, ALL_OF_IT + (uint32_t)f->fptr, *got);
	f->fptr += *got;
	reads++;
	return FR_OK;
}
void app_awake(void) {}
struct pace pace = { .there = AWAKE, .lies = ~0u }; /* it has a sensor, and is held upright: so each step asks for that (turned.h) */
int wires(int id, const uint8_t *out, int n, uint8_t *in, int m) { (void)id, (void)out, (void)n, (void)in, (void)m; return 1; }
uint8_t keys_again;
void keys_anew(void) {}
int have_wall;
int settings_code(void) { return 1; }
int style_take_wall(int store) { (void)store; return 1; }
void style_drop_wall(int store) { (void)store; }
int style_own_wall(void) { return 0; }
char toast[40];
int sounding(void) { return song.codec != 0; }
int np_bar[NBANDS];

/* What PNG borrows (photo_room.h): in silence all that a song needs, beside one as much as that leaves */
struct song song;
FIL song_file;
uint8_t song_in[INBUF + AFTER], more_buf[MORE_BUF + sizeof(song_wide)], codec_place[CODEC_PLACE];
uint32_t codec_mem[CODEC_MEM / 4], codec_more[CODEC_MORE / 4];
int on_air, chime_n = -1, np_paused, cut_song;
void codec_lend(void) {}
void app_song(int on) { (void)on; song_file.obj.fs = 0; }
static uint32_t leaves_us[SPARE_MOST];
static int its_spare(struct spare *s)
{
	static uint8_t at[SPARE_MOST][CODEC_MEM] __attribute__((aligned(4)));
	int n = 0;
	for (; n < SPARE_MOST && leaves_us[n]; n++)
		s[n] = (struct spare){ at[n], leaves_us[n] };
	return n;
}
static void a_song(const char *kind)
{
	static struct codec codec = { .spare = its_spare };
	static const struct { const char *name; uint32_t bytes[SPARE_MOST]; } leaves_[] = { { "wav", { CODEC_MEM, CODEC_MORE, 13200 } }, { "ape", { 16928, 2800 } },
		{ "mp3", { 12533, CODEC_MORE, 3836 } }, { "mp2", { 4096, CODEC_MORE - 32, 13200 } }, { "flac", { 16, CODEC_MORE, 7300 } }, { "aac", { 1612, 7000 } } };
	for (int i = 0; i < 6; i++)
		if (!strcmp(kind, leaves_[i].name)) {
			memcpy(leaves_us, leaves_[i].bytes, sizeof(leaves_us));
			song.codec = &codec;
			song.hz = 44100;
			song_file.obj.fs = (void *)&song;
		}
}
void app_ask(const struct icon *sign, const char *name, const char *line, const char *deed) { (void)sign, (void)name, (void)line, (void)deed; }
void app_say(const char *t) { say(t); say("\n"); }
void app_draw(int y, int h)
{
	uint32_t t = instructions();
	gfx_paint(app_photos.scene, y, h);
	drawing += instructions() - t;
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

static uint32_t longest, slowest; /* of all steps, and of all keys */
static void go_on(void)
{
	uint32_t t = instructions();
	app_photos.tick();
	t = instructions() - t;
	longest = t > longest ? t : longest;
}

/* A key, and all that follows from it */
static void press(int k, const char *what)
{
	uint32_t t = instructions(), first;
	app_photos.key(k);
	first = instructions() - t;
	slowest = first > slowest ? first : slowest;
	while (!is_complete())
		go_on();
	figure(instructions() - t, what);
	figure(first, "   of it until something of that is on the display");
}

static void small_ones(void)
{
	uint32_t t = instructions();
	while (stage != DONE || !settled)
		go_on();
	figure(instructions() - t, "   and then the small pictures for the next key");
}

static void open_and_show(void)
{
	uint32_t t = instructions(), first = 0;
	app_photos.open();
	app_draw(0, LCD_H); /* as the system does it then */
	while (!is_complete()) {
		go_on();
		if (now.n && !first)
			first = instructions() - t;
	}
	figure(instructions() - t, "instructions until the photo is complete");
	figure(first, "   of it until its first rows are there");
	figure(drawing, "   of it drawing");
	figure(reads, "reads");
	figure(blits, "pieces sent to the display");
	small_ones();
	while (bars)
		go_on();
	drawing = 0;
	app_draw(0, LCD_H);
	figure(drawing, "instructions for a whole screen from the copy");
}

/* It takes its time whatever a picture costs: how many of them are there? */
static void line_of_light(void)
{
	uint32_t t = instructions();
	pictures = blits = 0;
	cross();
	figure(instructions() - t, "the line of light");
	figure(pictures, "   pictures of it");
	figure(blits, "   pieces sent to the display");
}

/* All of them beside each other */
static void to_the_end(const char *what)
{
	uint32_t t = instructions();
	while (left)
		go_on();
	figure(instructions() - t, what);
}

static void beside_each_other(void)
{
	uint32_t t;
	int n = 0;
	app_photos.key(KEY_BACK);
	go_on(); /* it is laid out */
	to_the_end("back to all of them: the whole display, with soft pictures");
	for (int i = 0; i < 9; i++)
		n += find(top + 1 + i) != 0;
	t = instructions();
	while (stage != DONE || !settled)
		go_on();
	figure((instructions() - t) / (uint32_t)(9 - n), "a small picture");
	uint32_t most = longest;
	longest = 0;
	drawing = 0;
	app_draw(0, LCD_H);
	figure(drawing, "the whole display, with nine small pictures");
	app_photos.key(KEY_NEXT);
	to_the_end("one to the right");
	app_photos.key(KEY_DOWN);
	to_the_end("a row down");
	app_photos.key(KEY_DOWN);
	to_the_end("another row down: the others move up");
	figure(longest, "the longest step while drawing");
	t = instructions();
	n = 0;
	while (stage != DONE || !settled || left)
		go_on();
	figure(instructions() - t, "and then the three small pictures of the new row");
	note(nth);
	t = instructions();
	note(nth);
	figure(instructions() - t, "a soft picture");
	longest = most > longest ? most : longest;
}

/* The second word of what it was started with */
static void read_file(void)
{
	static char line[1024];
	uint32_t ask[2] = { (uint32_t)line, sizeof(line) }, n;
	host(0x15, ask);
	char *name = strchr(line, ' ') + 1, *kind = strchr(name, ' ');
	if (kind) { /* the third word: what plays beside it */
		*kind = 0;
		a_song(kind + 1);
	}
	for (n = 0; name[n]; n++)
		;
	uint32_t open_[3] = { (uint32_t)name, 1, n }, h = host(1, open_);
	if (h == ~0u) {
		check(0, "there is such a file");
		end("photo_speed");
	}
	size = host(0xc, &h);
	uint32_t read_[3] = { h, (uint32_t)ALL_OF_IT, size };
	host(6, read_);
	figure(size, "bytes");
}

extern uint32_t bss_start[], bss_end[];
void main(void)
{
	for (uint32_t *p = bss_start; p < bss_end; p++)
		*p = 0;
	REG(0xe000ed88) |= 0xf << 20; /* the float unit */
	__asm__ volatile("dsb\n isb");
	SYST[1] = 0xffffff;
	SYST[2] = 0;
	SYST[0] = 5;
	last = SYST[2];
	per_1000 = 1000;
	uint32_t t = instructions();
	two_million();
	per_1000 = 2000000000u / (instructions() - t);
	read_file();
	open_and_show();
	check(!why, "it is shown");
	if (!why && !is_gif()) {
		press(KEY_NEXT, "the next one");
		small_ones();
		press(KEY_PREV, "the one before");
		small_ones();
		press(KEY_DOWN, "turned");
		press(KEY_DOWN, "turned again");
		app_photos.key(KEY_MENU);
		press(KEY_PLAY, "enlarged");
		press(KEY_PLAY, "enlarged once more");
		press(KEY_NEXT, "moved");
		press(KEY_BACK, "the whole photo again");
		line_of_light();
	}
	if (!why && !is_gif())
		beside_each_other();
	figure(longest, "the longest step");
	figure(slowest, "the longest key");
	end("photo_speed");
}
__attribute__((section(".vectors"), used)) static void *const vectors[] = { (void *)0x20400000, (void *)start, (void *)hard_fault, (void *)hard_fault,
	(void *)hard_fault, (void *)hard_fault };
