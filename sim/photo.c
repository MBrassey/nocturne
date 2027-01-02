/* The program Photos alone, with memory checks on: the folder, the clock, the display and what else it needs of the system are here.
 *   photo show FILE OUT.ppm [KEYS]    what the display shows once nothing is left to do; FULL=1: the copy in memory instead, as it
 *                                     lies in the file and with all its colours. KEYS: n p m d b (Next, Prev, M, Down, Back), y (Play),
 *                                     N and P (held), and a number: so many ms pass
 * The folder has three photos, all like this one; FOLDER=dir: it has the files of that one instead, and FILE is one of them. FILM=dir: with
 * every change of the display a picture of it. GRID=1: it begins with all of them beside each other, and FILE is the chosen one; PLACES=1:
 * they lie in all four places for photos by turns and are shown together. Among the KEYS, x = the card is pulled out, or in again; e = the
 * storage does not answer any more, or does so again; w = the options, and then the wallpaper; t = the player is held another way; TILT=1: it
 * has a sensor for that, and is held upright at first; TILT=2: nobody counts steps, so that sleeps; HELD=R: it is held so from
 * the beginning; R, L and U = so that the buttons of the player are to its right, to its left, or below; O = it lies on its back
 *   photo moments FILE                again and again, disturbed at each moment: the copy has to become the same
 *   photo fuzz ROUNDS SEED FILE...    each round takes a file, damages it, and presses keys and draws parts of the display at random
 *                                     meanwhile; reads fail now and then, and half of the rounds begin with the grid
 * Both stop when a part of the display differs from what a full redraw gives. photos_test.py makes the files. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <dirent.h>
typedef DIR sys_dir;
#define DIR fat_dir /* FatFs has one, too */
#include <unistd.h>
#include "limit.h"
#define close photos_close /* unistd.h has one, too */
#include "../os/src/photos.c"
#include "diskio.h"
#include "turns.h"

static uint8_t *data;
static uint64_t size;
static struct { char name[256]; uint8_t *data; uint64_t size; int place; } files[4096]; /* the folder. No data: `data`; place: see source() */
static int nfiles;
static uint16_t panel[LCD_H][LCD_W];
static unsigned long reads, blits;
static int fail_every; /* reads */

static void failed_test(const char *what)
{
	printf("FAILED: %s\n", what);
	fflush(stdout);
	abort();
}
void sim_must(int ok, const char *what) { if (!ok) failed_test(what); }
void sim_note(const char *s) { (void)s; }
volatile uint32_t *sim_reg(uint32_t a) { static uint32_t r; (void)a; return &r; }
uint32_t cycles(void) { return (uint32_t)(time_us() * 96); }
uint32_t clock_ms(void) { return (uint32_t)(time_us() / 1000); }
void sim_work(unsigned us) { (void)us; } /* it is counted: turns.h */
void delay(uint32_t ms) { waited_us += ms * 1000; }
void wdt_feed(void) { turns_feed(); }
void player_fill(void) {} /* it feeds the watchdog only while a song plays */
volatile uint32_t key_inject;
uint8_t keys_again;
void keys_anew(void) {}
int keys_seek;
struct settings set = { .backlight = 7 };
void settings_save(void) {}
uint8_t next_value(int v, int n) { return (uint8_t)((v + 1) % n); }
void backlight_on(uint8_t l) { if (l > 10) failed_test("backlight"); }
int nand_system(uint32_t sector, uint32_t count, void *buf) { (void)sector; (void)count; (void)buf; return -1; } /* no letters but ours */
int can_write(int s) { return HAS(s); }
static void film(void);
void lcd_blit(int x, int y, int w, int h, const uint16_t *p)
{
	if (x < 0 || y < 0 || w < 1 || h < 1 || x + w > LCD_W || y + h > LCD_H) failed_test("drawn beyond the display");
	blits++;
	waited_us += (unsigned)(w * h) * 6 / 10;
	for (int j = 0; j < h; j++) memcpy(&panel[y + j][x], p + j * w, (size_t)w * 2);
	film();
}

/* the file and its folder */
char file_dir[256] = "/Photos", file_name[256] = "a.jpg", cwd[256] = "/Photos";
FILINFO fno;
uint16_t app_next;
uint8_t app_page, ringing;
int stores = 3;
uint32_t store_rev = 1;
const char *source(int kind, int i) { static const char *const at[] = { "/Photos", "/", "1:/Photos", "1:/" }; (void)kind; return at[i < 4 ? i : 2]; }
int same_name(const char *a, const char *b) { return !strcasecmp(a, b); }
const char *folder_name(void) { return "Photos"; }
void scroll_bar(int at, int sight, int all) /* as in shell/rows.c */
{
	if (all <= sight) return;
	int way = 136, h = way * sight / all < 14 ? 14 : way * sight / all;
	g_rrect(LCD_W - 2, 21, 2, way, 1, T->surface);
	g_rrect(LCD_W - 2, 21 + (way - h) * at / (all - sight), 2, h, 1, T->dim);
}
static int place_of(const char *dir)
{
	int i = 3;
	while (i && strcmp(dir, source(PHOTOS, i))) i--;
	return i;
}
static int broken; /* the storage did not answer just now */
static int answers(void)
{
	broken = fail_every && !(rand() % fail_every);
	waited_us += broken ? 30000 : 5; /* a read is tried four times before it counts as failed (sd.c): no step follows in the same tick */
	return !broken;
}
DSTATUS disk_status(BYTE d) { (void)d; return broken ? STA_NOINIT : 0; }
int next_entry(DIR *d, int kind)
{
	int i = (int)(d->dptr / 32);
	if (kind != PHOTOS) failed_test("not looking for photos");
	while (i < nfiles && files[i].place != d->obj.id) i++;
	if (i >= nfiles || !answers()) return 0;
	strcpy(fno.fname, files[i].name);
	fno.fattrib = 0;
	d->dptr = (DWORD)(i + 1) * 32;
	return 1;
}
FRESULT f_goto(DIR *d, DWORD at) { if (at % 32 || at / 32 >= (DWORD)nfiles) failed_test("no such place in the folder"); d->dptr = at; return answers() ? FR_OK : FR_DISK_ERR; }
static uint8_t *data_of(const FIL *f) { return files[f->obj.sclust].data ? files[f->obj.sclust].data : data; }
static void found(FIL *f, int i)
{
	memset(f, 0, sizeof(*f));
	f->obj.sclust = (DWORD)i;
	f->obj.objsize = files[i].data ? files[i].size : size;
}
int f_found(DIR *d, FIL *f)
{
	if (!d->dptr) failed_test("nothing was found");
	found(f, (int)(d->dptr / 32) - 1);
	return f->obj.objsize > 0;
}
int name_cmp(const char *a, const char *b) { return strcmp(a, b); }
int upper(int c) { return c >= 97 && c <= 122 ? c - 32 : c; }
int store_of(const char *path) { return path[0] == '1' ? OWN : CARD; }
void path_join(char *o, const char *d, const char *n) { sprintf(o, "%s%s%s", d, d[strlen(d) - 1] == '/' ? "" : "/", n); }
void pretty_name(char *o, int cap, const char *n) { const char *dot = strrchr(n, '.'); while (--cap && *n && n != dot) *o++ = *n++; *o = 0; }
static int quiet; /* only what is wrong is said */
/* The wallpaper of the listener is the only thing that Photos writes: files in /Style, of which their size and first bytes count */
static struct { char name[64]; uint32_t size; uint8_t head[64]; } style[4];
#define IS_STYLE(f) ((f)->obj.sclust >= 0xff00)
#define STYLE_OF(f) (&style[(f)->obj.sclust - 0xff00])
int have_wall;
static int style_at(const char *p) /* 4 = it is not there; -1 = it is no such file */
{
	const char *name = strstr(p, "/Style/");
	int i = 0;
	if (!name) return -1;
	while (i < 4 && strcmp(style[i].name, name + 7)) i++;
	return i;
}
int style_own_wall(void)
{
	int i = style_at("/Style/wallpaper.bmp");
	have_wall = i < 4;
	if (have_wall && (memcmp(style[i].head, "BM", 2) || style[i].size != LCD_W * LCD_H * 3 + (memcmp(style[i].head + 6, "\0\0\0", 4) ? 512 : 54))) failed_test("half a wallpaper");
	return have_wall;
}
FRESULT f_mkdir(const char *p) { if (strcmp(strrchr(p, '/'), "/Style")) failed_test("another folder is made"); return answers() ? FR_OK : FR_DISK_ERR; }
/* As in FatFs a file that could not be read or written says no from then on, at once, until it is opened again */
static FRESULT fails(FIL *f) { f->err = FR_DISK_ERR; return FR_DISK_ERR; }
FRESULT f_write(FIL *f, const void *b, UINT n, UINT *bw)
{
	*bw = 0;
	if (!IS_STYLE(f)) failed_test("a photo is written to");
	if (f->err || !answers()) return fails(f);
	for (UINT i = 0; i < n && f->fptr + i < sizeof(STYLE_OF(f)->head); i++) STYLE_OF(f)->head[f->fptr + i] = ((const uint8_t *)b)[i];
	f->fptr += *bw = n;
	STYLE_OF(f)->size = (uint32_t)f->fptr;
	return FR_OK;
}
/* A new wallpaper gets its name as style.c does it, but all at once: the power does not go here (photos_test.py, cuts). That code comes to where the rows
 * of the photo were made */
int settings_code(void) { memset(strip, rand(), 5120); return answers(); }
void sim_strip(const char *what) { (void)what; }
static int is_of_photo(int i) { return i < 4 && memcmp(style[i].head + 6, "\0\0\0", 4); }
static void gets_name(int i, const char *path)
{
	int was = style_at(path);
	if (was < 4) *style[was].name = 0;
	strcpy(style[i].name, strstr(path, "/Style/") + 7);
}
int style_take_wall(int store)
{
	int i = style_at(WALL_NEW), was = style_at(WALL_FILE);
	if (!HAS(store)) failed_test("the wallpaper goes to a storage that is not there");
	if (!is_of_photo(i) || style[i].size != LCD_W * LCD_H * 3 + 512) failed_test("half a photo is to be the wallpaper");
	if (!answers()) return 0;
	if (!quiet) printf("the wallpaper goes to the %s\n", store == CARD ? "card" : "player");
	if (was < 4 && !is_of_photo(was)) gets_name(was, WALL_BEFORE);
	gets_name(i, WALL_FILE);
	return 1;
}
void style_drop_wall(int store)
{
	int i = style_at(WALL_FILE), before = style_at(WALL_BEFORE);
	if (!HAS(store) || !answers()) return;
	if (i < 4) *style[i].name = 0;
	if (before < 4) gets_name(before, WALL_FILE);
}
static int file_at(const char *p)
{
	const char *name = strrchr(p, '/') + 1;
	char dir[300];
	int i = 0;
	snprintf(dir, sizeof(dir), "%.*s", (int)(name - p), p);
	if (strlen(dir) > 3) dir[strlen(dir) - 1] = 0;
	while (i < nfiles && (strcmp(files[i].name, name) || files[i].place != place_of(dir) || !HAS(store_of(p)))) i++;
	return i;
}
FRESULT f_open(FIL *f, const char *p, BYTE m)
{
	int i = style_at(p);
	if (i >= 0) {
		for (int k = 0; i == 4 && m & FA_WRITE && k < 4; k++)
			if (!*style[k].name) strcpy(style[i = k].name, strstr(p, "/Style/") + 7);
		if (i == 4) return FR_NO_FILE;
		memset(f, 0, sizeof(*f));
		if (m & FA_WRITE) style[i].size = 0;
		f->obj.sclust = 0xff00 + (DWORD)i;
		f->obj.objsize = style[i].size;
		return answers() ? FR_OK : fails(f);
	}
	if (m & FA_WRITE) failed_test("a photo is opened for writing");
	i = file_at(p);
	if (i == nfiles) return FR_NO_FILE;
	found(f, i);
	return answers() ? FR_OK : fails(f);
}
FRESULT f_close(FIL *f) { return IS_STYLE(f) && !answers() ? FR_DISK_ERR : FR_OK; }
FRESULT f_unlink(const char *p)
{
	int i = style_at(p);
	if (i >= 0) {
		if (i < 4) *style[i].name = 0;
		return i < 4 ? FR_OK : FR_NO_FILE;
	}
	i = file_at(p);
	if (i == nfiles) return FR_NO_FILE;
	free(files[i].data);
	memmove(files + i, files + i + 1, sizeof(files[0]) * (size_t)(--nfiles - i));
	return FR_OK;
}
FRESULT f_opendir(DIR *d, const char *p) { memset(d, 0, sizeof(*d)); d->obj.id = (WORD)place_of(p); return HAS(store_of(p)) && answers() ? FR_OK : FR_DISK_ERR; }
FRESULT f_closedir(DIR *d) { (void)d; return FR_OK; }
FRESULT f_lseek(FIL *f, FSIZE_t to)
{
	if (f->err) return fails(f);
	f->fptr = to > f->obj.objsize ? f->obj.objsize : to;
	return FR_OK;
}
FRESULT f_read(FIL *f, void *b, UINT n, UINT *br)
{
	uint64_t rest_ = f->obj.objsize - f->fptr;
	reads++;
	if (IS_STYLE(f)) {
		*br = 0;
		if (f->fptr + n > sizeof(STYLE_OF(f)->head)) failed_test("more of the wallpaper is read than its head");
		if (f->err || !answers()) return fails(f);
		memcpy(b, STYLE_OF(f)->head + f->fptr, *br = n < rest_ ? n : (UINT)rest_);
		return FR_OK;
	}
	turns_read((uint64_t)f->obj.sclust << 40 | f->fptr, n);
	if (f->err || !answers() || !HAS(files[f->obj.sclust].place / 2)) { *br = 0; return fails(f); }
	n = n > rest_ ? (UINT)rest_ : n;
	memcpy(b, data_of(f) + f->fptr, n);
	f->fptr += *br = n;
	return FR_OK;
}

/* the system around it */
static void whole(void) { g_rect(0, 0, LCD_W, LCD_H, T->bg); app_photos.scene(); } /* as in the shell */
void app_draw(int y, int h) { gfx_paint(whole, y, h); }
void app_say(const char *t) { if (!quiet) printf("says \"%s\"\n", t); }
void app_awake(void) {}
static int asked;
void app_ask(const struct icon *sign, const char *name, const char *line, const char *deed) { (void)sign, (void)name, (void)line, (void)deed; asked = 1; }
int bt_state, tape_on;
uint8_t alarm_near;
int ui_told(void) { return 0; }
char toast[64];

/* How the player is held: 0 to 2 as in turned.h, 3 = it lies flat */
struct pace pace; /* .there: 0 = it has no sensor */
static int lies = UPRIGHT;
static void feel(void) /* as steps_poll() does it */
{
	for (; pace.there & AWAKE && (int32_t)(clock_ms() - pace.due) >= 0; pace.due += 40)
		pace.lies = pace.lies << 2 | ((uint32_t)lies + 1) % 4;
}
static void felt(void) { if (pace.there == AWAKE) pace.lies = ((uint32_t)lies + 1) % 4 * 0x55555555; } /* ..and has done all the time */
int wires(int id, const uint8_t *out, int n, uint8_t *in, int m) /* it is woken, or sleeps again */
{
	if (id != SENSOR || n != 2 || *out != 0x11 || in || m || pace.there == AWAKE) failed_test("the sensor is told something else");
	pace.due = clock_ms();
	return 1;
}

/* What sounds meanwhile, and leaves less memory for PNG (photo_room.h): nothing; BESIDE=NAME: a song of that kind; "radio"; "tape" while something is
 * recorded. Each piece is one of its own here, so that nothing goes beyond it unseen. How much the decoders really leave is known to sim/fuzz.c. */
struct song song;
FIL song_file;
uint8_t song_in[INBUF + AFTER], more_buf[MORE_BUF + sizeof(song_wide)], codec_place[CODEC_PLACE];
uint32_t codec_mem[CODEC_MEM / 4], codec_more[CODEC_MORE / 4];
int on_air, chime_n = -1, np_paused, cut_song;
int np_bar[NBANDS];
int sounding(void)
{
	np_bar[rand() % NBANDS] = rand() % 256; /* anything */
	return song_file.obj.fs != 0;
}
static const struct { const char *name; uint32_t bytes[SPARE_MOST]; } unused[] = { { "wav", { CODEC_MEM, CODEC_MORE, 13200 } }, { "ape", { 16928, 2800 } },
	{ "ape-high", { 1896, 2800 } }, { "mp3", { 12533, CODEC_MORE, 3836 } }, { "mp2", { 4096, CODEC_MORE - 32, 13200 } }, { "flac", { 16, CODEC_MORE, 7300 } },
	{ "aac", { 1612, 7000 } }, { "vorbis", { 0 } }, { "wma", { 0 } } };
#define KINDS_OF_SONGS ((int)(sizeof(unused) / sizeof(*unused)))
static uint8_t *left_by[KINDS_OF_SONGS][SPARE_MOST];
static int song_kind, song_went; /* so often it had to stop for a photo */
static int its_spare(struct spare *s)
{
	int n = 0;
	for (; n < SPARE_MOST && unused[song_kind].bytes[n]; n++) {
		uint8_t **at = &left_by[song_kind][n];
		if (!*at) *at = malloc(unused[song_kind].bytes[n]);
		s[n] = (struct spare){ *at, unused[song_kind].bytes[n] };
	}
	return n;
}
static void noise(void *at, size_t n) { for (uint8_t *p = at; n--;) *p++ = (uint8_t)rand(); }
static void plays(int kind) /* -1: nothing does. Whoever has borrowed something is not asked */
{
	static struct codec codec;
	codec.spare = kind < 7 ? its_spare : 0;
	song_file.obj.fs = 0;
	if (kind >= 0) {
		song_kind = kind;
		memset(&song, 0, sizeof(song));
		song.codec = &codec;
		song.hz = 44100;
		song_file.obj.fs = (void *)&song;
	}
	noise(song_in, sizeof(song_in)), noise(more_buf, sizeof(more_buf)), noise(codec_place, sizeof(codec_place));
	noise(codec_mem, sizeof(codec_mem)), noise(codec_more, sizeof(codec_more));
	for (int i = 0; kind >= 0 && i < SPARE_MOST; i++)
		if (left_by[kind][i]) noise(left_by[kind][i], unused[kind].bytes[i]);
}
static void sounds(const char *name)
{
	plays(-1);
	on_air = !strcmp(name, "radio");
	tape_on = !strcmp(name, "tape");
	for (int i = 0; i < KINDS_OF_SONGS; i++)
		if (!strcmp(name, unused[i].name)) plays(i);
}
void codec_lend(void) { if (song_file.obj.fs || on_air || tape_on) failed_test("the decoder's place is in use"); }
void app_song(int on)
{
	song_went += !on;
	if (on) plays(song_kind);
	else song_file.obj.fs = 0;
}

/* The longest time in which it answers no button. STEP=MS tells about those that are longer than that */
static unsigned most_ms;
static uint64_t looked;
static void waits(const char *what)
{
	unsigned ms = (unsigned)((time_us() - looked) / 1000);
	if (what && ms > most_ms) most_ms = ms;
	if (what && getenv("STEP") && ms > (unsigned)atoi(getenv("STEP"))) printf("%s: %u ms, then stage %d, unit %d, kind %d, %lu reads\n", what, ms, stage, unit, kind, reads);
	looked = time_us();
}
int keys_poll(void) { waits("waiting"); return KEY_NONE; }

/* There is nothing left to do. */
static int done(void) { return stage == DONE && settled && !left && !(merged && seen != store_rev); }

/* LOG=1: what happens, for a round that fails */
static void report(const char *what)
{
	static const char *const name[] = { "DONE", "WORK", "HEAD", "SKIP", "LIST", "NEXT", "READY", "PLAN", "TAKE", "KEEP", "OTHER", "CHUNKS", "FOLDER", "GO", "MEET", "LAY", "FILL", "SAVE" };
	static int last[7];
	int here[7] = { stage, aside, why, nth, menu, slides, many };
	if (!getenv("LOG") || (!what && !memcmp(last, here, sizeof(here)))) return;
	memcpy(last, here, sizeof(here));
	fprintf(stderr, "%9.1f %s%s%-6s of %d (of %d)%s%s%s%s, for %d; %d blocks, level %d, was %d\n", time_us() / 1000., what ? what : "", what ? " -> " : "", name[stage], nth, photos,
		many ? ", grid" : "", why ? ", why" : "", menu ? ", options" : "", slides ? ", slideshow" : "", aside, now.n, now.level, was.n);
}

static void tick_once(void)
{
	wdt_feed(); /* as main() does it */
	feel();
	uint64_t t = time_us();
	unsigned long r = reads;
	waits(0);
	app_photos.tick();
	waits("a step");
	report(0);
	if (reads - r > 20000) failed_test("a tick that reads and reads");
	waited_us += time_us() - t < 1000 ? 1000 : 100;
}

/* BAD=NAME: what was on the display and what a full redraw gives, NAME.was.ppm and NAME.ppm */
static void ppm(const char *name);
static void bad(uint16_t (*was)[LCD_W])
{
	char name[300];
	if (!getenv("BAD")) return;
	snprintf(name, sizeof(name), "%s.ppm", getenv("BAD"));
	ppm(name);
	memcpy(panel, was, sizeof(panel));
	snprintf(name, sizeof(name), "%s.was.ppm", getenv("BAD"));
	ppm(name);
}

/* The photos beside each other: every pixel has to be what a full redraw gives, at any moment, unless rows are known to be out of date. A small
 * picture that is being made anew because of its size may be better on the display than what there is of it in memory. */
static int made_anew(int x, int y)
{
	for (int i = top + 1; i <= top + nx * ny && i <= photos; i++) {
		struct field f = field_of(i, i == nth);
		if (!find(i) && x >= f.x && x < f.x + f.w && y >= f.y && y < f.y + f.h) return 1;
	}
	return 0;
}
static void same(void)
{
	static uint16_t was[LCD_H][LCD_W];
	if (left || stage == LAY) return;
	memcpy(was, panel, sizeof(was));
	app_draw(0, LCD_H);
	for (int i = 0; i < LCD_W * LCD_H; i++)
		if (was[i / LCD_W][i % LCD_W] != panel[i / LCD_W][i % LCD_W] && !made_anew(i % LCD_W, i / LCD_W)) {
			printf("%d, %d: ", i % LCD_W, i / LCD_W);
			bad(was);
			failed_test("the grid on the display is out of date");
		}
}

/* What stays on the display has to be what a full redraw gives: exactly in the title line and around the photo, and nearly in the photo, as the copy
 * may have become coarser since. */
static void compare(void)
{
	static uint16_t was[LCD_H][LCD_W];
	if (!shown) return;
	memcpy(was, panel, sizeof(was));
	int had_bars = bars;
	int said = why, number = nth;
	unsigned long drawn = blits;
	for (int i = 0; done() && !bars && !menu && !slides && i < 50; i++) {
		tick_once();
		if (blits != drawn && pace.there) return; /* it has turned */
		if (blits != drawn) failed_test("nothing goes on, but it draws");
	}
	if (many) {
		same();
		for (int i = top + 1; i <= top + nx * ny && i <= photos; i++) { /* and all are there, sharp and soft, or it is known why not */
			const struct small *s = find(i);
			if (!s) failed_test("a field stays empty");
			if (s->end == s->at ? !fail_every && !s->level && !s->about.anim : is_soft(s) || !soft(i)) failed_test("a small picture is not as it should be");
		}
		return;
	}
	app_draw(0, LCD_H);
	for (int i = 0; !done() && !menu; i++) { /* GIF starts again */
		tick_once();
		if (i > 1000000) failed_test("it does not come back"); /* some wait for minutes */
	}
	if (why != said || bars != had_bars || number != nth || !shown) return; /* or the slideshow has gone on meanwhile */
	set_area(0, 0, view.w, view.h);
	for (int i = 0, far_off = 0; i < LCD_W * LCD_H; i++) {
		int x = i % LCD_W, y = i / LCD_W, light = !menu && !why && view.w && (x < area.x0 || x >= area.x1 || y < area.y0 || y >= area.y1);
		int a = was[i / LCD_W][i % LCD_W], b = panel[i / LCD_W][i % LCD_W];
		far_off += abs((a >> 11) - (b >> 11)) > 7 || abs((a >> 6 & 31) - (b >> 6 & 31)) > 7 || abs((a & 31) - (b & 31)) > 7;
		if (y < HDR_H || light ? a != b : far_off > 200 && now.level < 40) { /* coarser than that: noise, not a photo */
			printf("%d, %d: ", x, y);
			bad(was);
			failed_test("the display is out of date");
		}
	}
}

static uint8_t copied[168][168][3];
static void pixels_of(const struct copy *from)
{
	int wide = across(from), at = from->at;
	for (int i = 0; i < from->n; at = behind(at), i++) {
		int16_t c[3][64];
		in_at = (uint32_t)at * 8 + 8;
		for (int k = 0; k < 3; k++) { unpack(c[k], from->level); to_pixels(c[k], 14); }
		for (int n = 0; n < 64; n++) {
			float l = c[0][n] / 8.f + 128, b = c[1][n] / 8.f, r = c[2][n] / 8.f, v[3] = { l + 1.402f * r, l - .344f * b - .714f * r, l + 1.772f * b };
			for (int k = 0; k < 3; k++) copied[i / wide * 8 + n / 8][i % wide * 8 + n % 8][k] = (uint8_t)(v[k] < 0 ? 0 : v[k] > 255 ? 255 : v[k] + .5f);
		}
	}
}

/* Nothing is missing there: all of the photo is in memory, and this field of the display is black in it. The small picture inside a damaged file
 * may show something else than the large one does. */
static int black_in(const struct copy *c, int left_, int top_)
{
	int most = 0;
	if (!view.w || !is_whole(c) || !is_full(c) || c->from) return 0;
	pixels_of(c);
	for (int q = 0; q < view.h; q++)
		for (int p = 0; p < view.w; p++) {
			int n = place(p, q), x = n % LCD_W - left_, y = n / LCD_W - top_;
			if (x < 0 || x > 7 || y < 0 || y > 7) continue;
			const uint8_t *v = copied[(view.y + q) * c->th / view.th][(view.x + p) * c->tw / view.tw];
			for (int k = 0; k < 3; k++) most = v[k] > most ? v[k] : most;
		}
	return most < 24;
}

/* What has been seen stays in sight, also while it is being made anew: the system may want any part again at any time. A rough
 * copy of a damaged photo may differ much from the fine one; there it only counts what has become black. What lies under the bars follows later, and so do the last rows when it is complete. */
static void holes(void)
{
	static uint16_t before[LCD_H][LCD_W];
	int gone = 0, differs = 0;
	if (many) same();
	if (many || !shown || menu || it.anim || why) return;
	memcpy(before, panel, sizeof(before));
	app_draw(0, LCD_H);
	for (int f = 0; f < LCD_W * LCD_H / 64; f++) { /* fields of 8 x 8 */
		int d[3] = { 0, 0, 0 }, had = 0, has = 0, top = f / (LCD_W / 8) * 8;
		if ((bars && (top < SHADE || top + 8 > LCD_H - SHADE)) || top + 8 > LCD_H - left) continue;
		for (int i = 0; i < 64; i++) {
			int a = before[f / (LCD_W / 8) * 8 + i / 8][f % (LCD_W / 8) * 8 + i % 8], b = panel[f / (LCD_W / 8) * 8 + i / 8][f % (LCD_W / 8) * 8 + i % 8];
			d[0] += (a >> 11) - (b >> 11), d[1] += (a >> 6 & 31) - (b >> 6 & 31), d[2] += (a & 31) - (b & 31);
			had += (a >> 11) > 2 || (a >> 6 & 31) > 2 || (a & 31) > 2, has += b != 0; /* what was nearly black may become black */
		}
		gone += had == 64 && !has && !(quiet && !now.n && black_in(&was, f % (LCD_W / 8) * 8, top));
		differs += abs(d[0]) > 200 || abs(d[1]) > 200 || abs(d[2]) > 200;
	}
	if (gone || (differs > 8 && now.level < 40 && !quiet)) {
		bad(before);
		printf("%d fields black, %d different: ", gone, differs);
		failed_test("a part of the photo is gone or different");
	}
}

static uint64_t complete; /* since then */
static int page; /* it has said at some time that it cannot show it */
static int under_menu(void) { return menu && walls < 2; } /* the options may open by themselves, after a wallpaper: nothing goes on under them */
static void run(unsigned ms) /* 0 = until it is done and the title is gone */
{
	uint64_t from = time_us(), end = from + (ms ? ms : 600000) * 1000ull, look = from + 150000;
	complete = 0;
	while (time_us() < end && (ms || (!under_menu() && (!done() || (bars && !why))))) {
		tick_once();
		if (!is_complete()) complete = time_us();
		page = why ? why : page;
		if (getenv("HOLES") && time_us() > look) {
			holes();
			look = time_us() + 150000 + (time_us() - from) / 4; /* what is drawn makes the rows at hand begin again */
		}
	}
	if (!ms && !done() && !under_menu() && !it.anim) failed_test("it takes ten minutes");
	if (done()) compare();
}

static void ppm(const char *name);
static void film(void)
{
	static uint16_t last[LCD_H][LCD_W];
	static int n;
	char name[300];
	if (!getenv("FILM") || !memcmp(last, panel, sizeof(last))) return;
	memcpy(last, panel, sizeof(last));
	snprintf(name, sizeof(name), "%s/%05d-%07.1f.ppm", getenv("FILM"), n++, time_us() / 1000.);
	ppm(name);
}

static void ppm(const char *name)
{
	FILE *o = fopen(name, "wb");
	fprintf(o, "P6 %d %d 255\n", LCD_W, LCD_H);
	for (int i = 0; i < LCD_W * LCD_H; i++) {
		int c = panel[i / LCD_W][i % LCD_W];
		fputc((c >> 11) * 255 / 31, o); fputc((c >> 5 & 63) * 255 / 63, o); fputc((c & 31) * 255 / 31, o);
	}
	fclose(o);
}

static void full(const char *name) /* the copy */
{
	pixels_of(&now);
	FILE *o = fopen(name, "wb");
	fprintf(o, "P6 %d %d 255\n", now.w, now.h);
	for (int y = 0; y < now.h; y++) fwrite(copied[y], 3, now.w, o);
	fclose(o);
}

static uint8_t *read_all(const char *name, uint64_t *n)
{
	FILE *f = fopen(name, "rb");
	if (!f) { perror(name); exit(1); }
	fseek(f, 0, SEEK_END);
	*n = (uint64_t)ftell(f);
	rewind(f);
	uint8_t *b = malloc(*n + 1);
	if (fread(b, 1, *n, f) != *n) exit(1);
	fclose(f);
	return b;
}

static void the_end_of_it(void)
{
	app_photos.close();
	if (pace.there == LENT) failed_test("the sensor stays awake");
}

static void card(void) /* in or out */
{
	stores ^= 1;
	store_rev++;
	if (HAS(store_of(file_dir)) || !*file_dir) app_draw(0, LCD_H); /* as the shell does it; otherwise the program ends */
}

static int press(char c)
{
	if (c == 'x') {
		card();
		return HAS(store_of(file_dir));
	}
	if (c == 't') { /* it is held another way */
		lies = rand() % 4;
		return 1;
	}
	static const char ways[] = "RLUO"; /* or so that its buttons are to the right, to the left, or below; or on its back */
	if (c && strchr(ways, c)) {
		lies = (int)(strchr(ways, c) - ways);
		return 1;
	}
	if (c == 'w' && menu && for_home()) /* its row in the options */
		chosen = AS_WALL, c = 'y';
	else if (c == 'w')
		c = 'm';
	if (c == 'e') { /* the storage does not answer any more, or does so again */
		fail_every = !fail_every;
		return 1;
	}
	const char *names = "npmdbyNP";
	static const int keys[] = { KEY_NEXT, KEY_PREV, KEY_MENU, KEY_DOWN, KEY_BACK, KEY_PLAY, KEY_FWD, KEY_RWD };
	wdt_feed();
	waits(0);
	int there = app_photos.key(keys[strchr(names, c) - names]);
	waits("a key");
	if (asked) { /* and the answer */
		asked = 0;
		if (rand() % 2) there = app_photos.key(KEY_YES);
		waits("the answer");
		app_draw(0, LCD_H);
	}
	report((char[]){ 'k', 'e', 'y', ' ', c, 0 });
	return there;
}

/* Most damage goes where the file says what follows: into its first part and behind markers. */
static void damage(void)
{
	int how = rand() % 8;
	if (!size || how == 0) return;
	if (how == 1) size = (uint64_t)rand() % size;
	uint64_t head = size < 700 ? size : 700;
	for (int n = 1 << rand() % 6; n-- && size; ) {
		uint64_t at = (uint64_t)rand() % (how < 5 && head ? head : size);
		for (uint64_t i = at; how == 4 && i + 1 < size; i++) /* right behind the next marker */
			if (data[i] == 0xff && data[i + 1] > 0xbf) { at = i + 2 + (uint64_t)rand() % 20; break; }
		if (at >= size) continue;
		int r = rand() % 5;
		data[at] = (uint8_t)(r == 0 ? 0 : r == 1 ? 255 : r == 2 ? data[at] + 1 : r == 3 ? data[at] ^ 1 << rand() % 8 : rand());
	}
	if (how == 6) { /* a piece is missing */
		uint64_t at = (uint64_t)rand() % size, n = 1 + (uint64_t)rand() % (size - at < 600 ? size - at : 600);
		memmove(data + at, data + at + n, size - at - n);
		size -= n;
	}
}

static void folder_of(const char *file)
{
	const char *dot = strrchr(file, '.'), *from = getenv("FOLDER");
	if (!from) {
		for (nfiles = 0; nfiles < 3; nfiles++) {
			sprintf(files[nfiles].name, "%c%s", "bca"[nfiles], dot ? dot : ".jpg");
			files[nfiles].place = getenv("PLACES") ? 2 : 0; /* on the player itself, so that they are there without a card */
		}
		sprintf(file_name, "a%s", dot ? dot : ".jpg");
		strcpy(file_dir, source(PHOTOS, files[0].place));
		return;
	}
	sys_dir *d = opendir(from);
	for (struct dirent *e; (e = readdir(d));) {
		char path_[600];
		if (e->d_name[0] == '.') continue;
		snprintf(path_, sizeof(path_), "%s/%s", from, e->d_name);
		files[nfiles].data = read_all(path_, &files[nfiles].size);
		files[nfiles].place = getenv("PLACES") ? nfiles & 3 : 0;
		strcpy(files[nfiles++].name, e->d_name);
	}
	closedir(d);
	strcpy(file_name, strrchr(file, '/') ? strrchr(file, '/') + 1 : file);
	for (int i = 0; i < nfiles; i++)
		if (!strcmp(files[i].name, file_name)) strcpy(file_dir, source(PHOTOS, files[i].place));
}

static int begin_with(int grid_, int all)
{
	if (all) *cwd = 0;
	app_page = grid_ ? 0 : PHOTO_OPEN;
	return app_photos.open();
}

/* A round: 10 = the photo is on the display at the end, 11 = a message is, 12 = left before */
static int one_round(unsigned seed, char **names, int n)
{
	int there = 1;
	srand(seed);
	quiet = 1;
	data = read_all(names[rand() % n], &size);
	damage();
	if (getenv("KEEP")) { FILE *f = fopen(getenv("KEEP"), "wb"); fwrite(data, 1, size, f); fclose(f); }
	limit(100, SIG_DFL);
	nfiles = 1 + rand() % 4 * (rand() % 20);
	int places_ = rand() % 3 == 0, grid_ = rand() % 2, own = rand() % nfiles;
	for (int i = 0; i < nfiles; i++) {
		sprintf(files[i].name, "%c%d.jpg", 'a' + rand() % 26, i);
		files[i].place = places_ ? rand() % 4 : 0;
		if (rand() % 3) files[i].data = read_all(names[rand() % n], &files[i].size); /* the others are damaged like that one */
	}
	strcpy(file_name, files[own].name);
	strcpy(file_dir, source(PHOTOS, files[own].place));
	fail_every = rand() % 4 ? 0 : 5 + rand() % 200;
	set.photos = (uint8_t)(rand() % 8);
	plays(rand() % (KINDS_OF_SONGS + 1) - 1);
	set.speed = (uint8_t)(rand() % 4 ? 0 : 5);
	pace.there = (uint8_t)(rand() % 6); /* often there is none; or nobody counts steps, and it sleeps */
	pace.there = pace.there > ASLEEP ? 0 : pace.there;
	if (rand() % 2) felt();
	strcpy(style[0].name, rand() % 2 ? "wallpaper.bmp" : ""); /* one of a computer */
	style[0].size = 54 + LCD_W * LCD_H * 3;
	memcpy(style[0].head, "BM", 2);
	style_own_wall();
	if (!begin_with(grid_, places_)) return 12;
	app_draw(0, LCD_H);
	for (int keys = rand() % 3 ? rand() % 12 : 0; keys-- && there; key_inject = 0) {
		run(1 + (unsigned)(rand() % 4 ? rand() % 60 : rand() % 3000));
		if (rand() % 3 == 0) app_draw(rand() % 160 - 20, 1 + rand() % 160);
		if (rand() % 4 == 0) plays(rand() % (KINDS_OF_SONGS + 1) - 1);
		there = press(places_ && rand() % 8 == 0 ? 'x' : "npmdbyNPmdyymdwwtt"[rand() % 18]);
	}
	if (!there) return 12;
	run(slides || menu || it.anim ? 3000 : 0);
	the_end_of_it();
	style_own_wall();
	return why ? 11 : 10;
}

/* The numbers of all blocks of the copy (the bits between two blocks mean nothing) */
static void numbers_of(int16_t (*to)[3][64])
{
	int at = now.at;
	for (int i = 0; i < now.n; at = behind(at), i++) {
		in_at = (uint32_t)at * 8 + 8;
		for (int k = 0; k < 3; k++) unpack(to[i][k], now.level);
	}
}

/* So many fields of 8 x 8 pixels are black in the middle of the photo, which has no black there itself. */
static int black(void)
{
	int n = 0;
	set_area(0, 0, view.w, view.h);
	for (int y = area.y0; y + 8 <= area.y1; y += 8)
		for (int x = area.x0; x + 8 <= area.x1; x += 8) {
			int any = 0;
			for (int i = 0; i < 64; i++) any |= panel[y + i / 8][x + i % 8];
			n += !any;
		}
	return n;
}

/* At each moment while it is being made: the display is drawn once more, or one goes on to the next photo (which is the same
 * here), or turns it, by turns (ALL=1: each of them every time). After the first two the copy has to be as if nothing had been,
 * number by number; the turned one is to look as if it had been turned at the end. Whichever way it is turned, to a larger view or to
 * a smaller one, no part of it is black for a moment. */
static int moments(void)
{
	static int16_t want[BLOCKS][3][64], got[BLOCKS][3][64];
	static uint16_t turned[LCD_H][LCD_W];
	int cuts = 0, waits = 0, last = 0, times = 0;
	run(0);
	struct copy first = now;
	numbers_of(want);
	press('d');
	run(0);
	memcpy(turned, panel, sizeof(turned));
	press('d'), press('d'), press('d');
	run(0);
	for (int at = 0; !last; at++)
		for (int how = 0; how < 3; how++) {
			if (how != at % 3 && !getenv("ALL")) continue;
			press('n');
			for (int i = 0; i < at && stage != DONE; i++) tick_once();
			times++;
			last |= stage == DONE;
			cuts += cut.by != 0;
			waits += lost == WAITS;
			if (how == 0) app_draw(at % 2 ? at * 37 % LCD_H : 0, at % 4 ? LCD_H : HDR_H);
			if (how == 1) press('n');
			if (how == 2) press('d');
			if (how == 2 && black()) failed_test("turned, a part of it is black");
			run(0);
			if (how < 2) {
				numbers_of(got);
				if (memcmp(&now, &first, sizeof(now)) || memcmp(got, want, sizeof(got))) failed_test("not the same copy as undisturbed");
				continue;
			}
			long differs = 0;
			for (int i = 0; i < LCD_W * LCD_H; i++) {
				int a = turned[i / LCD_W][i % LCD_W], b = panel[i / LCD_W][i % LCD_W];
				differs += abs((a >> 11) - (b >> 11)) + abs((a >> 6 & 31) - (b >> 6 & 31)) + abs((a & 31) - (b & 31));
			}
			if (differs > LCD_W * LCD_H * 3 * 2) { printf("%ld: ", differs); failed_test("turned, it looks different"); }
			press('d'), press('d'), press('d');
			run(0);
		}
	press('d');
	run(0);
	for (int at = last = 0; !last; at += 1 + !getenv("ALL")) {
		press('n');
		for (int i = 0; i < at && stage != DONE; i++) tick_once();
		last = stage == DONE;
		press('d');
		if (black()) { printf("%d fields after %d steps: ", black(), at); failed_test("turned once more, a part of it is black"); }
		press('d'), press('d'), press('d');
		run(0);
		times++;
	}
	printf("disturbed %d times, %d while the copy was being shortened, %d with rows waiting for that (level %d)\n", times, cuts, waits, first.level);
	return !cuts || !waits;
}

/* Each in a process of its own: the variables are new, as on the player. */
static int fuzz(int rounds, unsigned seed, char **names, int n)
{
	int got[3] = { 0, 0, 0 }, bad = 0, how;
	struct { unsigned ms, seed, unfed, unfed_seed; } *most = mmap(0, sizeof(*most), PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANONYMOUS, -1, 0);
	for (int i = 0; i < rounds; i++) {
		fflush(stdout);
		int child = fork();
		if (!child) {
			int r = one_round(seed + (unsigned)i, names, n);
			turns_feed();
			if (most_ms > most->ms) most->ms = most_ms, most->seed = seed + (unsigned)i;
			if (turns_unfed / TURNS_PER_MS > most->unfed) most->unfed = (unsigned)(turns_unfed / TURNS_PER_MS), most->unfed_seed = seed + (unsigned)i;
			exit(r);
		}
		waitpid(child, &how, 0);
		if (WIFEXITED(how) && WEXITSTATUS(how) >= 10 && WEXITSTATUS(how) < 13) got[WEXITSTATUS(how) - 10]++;
		else if (++bad < 9) printf("FAILED: round %u\n", seed + (unsigned)i);
	}
	printf("it answers after %u ms at most (%u), %u ms without the watchdog (%u)\n", most->ms, most->seed, most->unfed, most->unfed_seed);
	printf("%d damaged files: %d shown, %d refused, %d left before, %d failed\n", rounds, got[0], got[1], got[2], bad);
	return bad || most->ms > 250 || most->unfed > 1000;
}

int main(int n, char **v)
{
	if (n < 3) return 1;
	limit(600, SIG_DFL);
	battery_now = 6;
	if (!strcmp(v[1], "fuzz")) return fuzz(atoi(v[2]), (unsigned)atoi(v[3]), v + 4, n - 4);
	data = read_all(v[2], &size);
	folder_of(v[2]);
	fail_every = getenv("ERR") ? atoi(getenv("ERR")) : 0;
	sounds(getenv("BESIDE") ? getenv("BESIDE") : "");
	if (getenv("SPEED")) set.speed = (uint8_t)atoi(getenv("SPEED")); /* and that song goes at another speed */
	pace.there = getenv("TILT") ? (uint8_t)atoi(getenv("TILT")) : 0;
	if (getenv("HELD")) press(*getenv("HELD"));
	felt();
	if (!begin_with(getenv("GRID") != 0, getenv("PLACES") != 0)) printf("not opened\n");
	app_draw(0, LCD_H);
	if (!strcmp(v[1], "moments")) return moments();
	if (n < 4) return 1;
	if (n < 5 || *v[4] != '0') run(0); /* else the keys come before it is complete */
	for (char *k = n > 4 ? v[4] : ""; *k;) {
		if (*k >= '0' && *k <= '9') { run((unsigned)strtoul(k, &k, 10)); continue; }
		if (!press(*k++)) { printf("ended\n"); break; }
		if (*k < '0' || *k > '9') run(0);
	}
	if (getenv("ERR")) run(0);
	if (page) printf("cannot be shown: %d\n", page);
	printf("%dx%d level %d, %lu bytes, %lu reads, %lu blits, complete at %.1f of %.1f ms\n", full_w, full_h, now.level, (unsigned long)now.end, reads, blits, complete / 1000., time_us() / 1000.);
	printf("%lu thousand turns, answers after %u ms at most, %lu ms without the watchdog\n", turns_all / 1000, most_ms, turns_unfed / TURNS_PER_MS);
	for (struct small *k = kept; getenv("KEPT") && k < kept + keeps(); k++)
		if (k->nth) printf("small one of %d: %dx%d level %d, %d bytes\n", k->nth, k->tw, k->th, k->level, k->end - k->at);
	if (getenv("FULL")) full(v[3]); else ppm(v[3]);
	the_end_of_it();
	return page ? 2 : 0;
}
