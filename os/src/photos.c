/* Photos: the pictures of a folder, beside each other (many, photo_grid.h) and each as large as the display. See app.h.
 *
 * tick() reads a picture in small steps, so every button works at once. What there is of it is on the display with the key: a small
 * picture that was made of it before. Then comes whatever gives a better view of it quickly: the picture that cameras put inside, or the
 * first scan of a progressive file; then the real one, which replaces it row by row. When that is complete, the small pictures of the photos
 * beside it are made, for the next key. What is on the display is always drawn from the copies in memory (photo_copy.h), but for GIF
 * (photo_gif.h).
 *
 * The program is larger than its place in memory. Eight parts of it take turns there, behind what is always needed: one that
 * finds out what a file has and what is to be done next (photo_head.h), one for the data of JPEG (jpeg_data.h), one for that of other files
 * (photo_bmp.h, photo_gif.h), one for the options and the folder (photo_menu.h), one for all that is around a photo and over it, and for
 * the way to the next one (photo_view.h), one for the grid (photo_grid.h), and two for PNG: the data (photo_png.h), and what the file has and
 * where there is memory for it (photo_room.h). They do not know each other: the linker makes sure. That for the data of PNG is larger than the
 * others: it lies over what these share, too (SHARED). So only they may use that, and nothing that is always there: the linker sees to it. */
#include <stddef.h>
#include <string.h>
#include "app.h"
#include "library.h"
#include "settings.h"
#include "alarm.h"
#include "ui.h"
#include "keys.h"
#include "player.h"
#include "shuffle.h"
#include "bits.h"
#include "load.h"
#include "nand.h"
#include "ff.h"
#include "fs.h"
#include "diskio.h"
#include "codec.h"
#include "radio.h"
#include "tapes.h"
#include "chime.h"
#include "style.h"
#include "turned.h"
#undef PLACES

enum { HEADS, JPEG, MORE, MENU, VIEW, GRID, ROOM, PNG, LIGHT };
static uint8_t part_in; /* the one that is there, + 1 */
#define ALWAYS inline __attribute__((always_inline))
#ifdef SIM
void sim_must(int ok, const char *what);
void sim_work(unsigned us); /* what takes the player time takes the simulator's clock some, too */
#define PART(which) __attribute__((noinline))
#define ALSO(which)
#define CONST(which)
#define DATA(which)
static int at_work; /* so many functions of a part are running: no other part may take its place meanwhile */
static void leaves(const int *here) { at_work -= *here; }
#define AT_WORK __attribute__((cleanup(leaves), unused)) const int here_ = (at_work++, 1)
#define HERE(which) sim_must(part_in == which + 1, "a part of Photos that is not there"); AT_WORK
#define SHARED
#define SHARED_HERE() sim_must(part_in && part_in != PNG + 1, "what the parts of Photos share is not there"); AT_WORK
#define SPENT(cycles) sim_work((unsigned)(cycles) / 96)
#else
#define PART(which) __attribute__((noinline, section(".photos_" #which))) /* a function that others call, */
#define ALSO(which) __attribute__((section(".photos_" #which)))           /* one for the part itself, */
#define CONST(which) __attribute__((section(".photos_" #which "_const"))) /* and its tables */
#define DATA(which) __attribute__((section(".photos_" #which "_data")))   /* variables that last as long as it is there */
#define HERE(which) (void)0
#define SHARED __attribute__((noinline, section(".photos_shared")))       /* what several parts use, but not that for the data of PNG */
#define SHARED_HERE() (void)0
#define SPENT(cycles) (void)0
#endif
#define SLICE (4 * 96000) /* cycles at a time */
#define NAME 128          /* bytes of a name on show, as in shell.h */

/* ---------- what is going on ---------- */

/* What comes next: nothing, but for small pictures; the data of the file; a piece of its head; the rest of a scan, or all of them; a pass is
 * complete; all is known for another one; the memory for it (PNG); a row of a small picture from the large one; that is complete, or it cannot be
 * made; the head of another kind of file; a piece of that (PNG); the folder; and then on to a photo in it; how that is to lie; how all of them are
 * to lie; it is to cover the display; and to be the wallpaper then. */
enum { DONE, WORK, HEAD, SKIP, LIST, NEXT, READY, PLAN, TAKE, KEEP, OTHER, CHUNKS, FOLDER, GO, MEET, LAY, FILL, SAVE };
static uint8_t stage;
static uint8_t then;            /* the one after FOLDER */
static uint8_t kind;            /* of the file: JPEG, PNG, or MORE for BMP and GIF */
static uint8_t small, listed;   /* the picture inside is being read; all scans are known */
static uint8_t many;            /* the photos are beside each other, and one of them is chosen: */
static uint8_t nx, ny;          /* so many in a row, so many rows are to be seen, */
static int top;                 /* and so many photos lie above those */
static uint8_t shown;           /* the display shows this photo, not the one before: a slideshow gets it ready in time */
static uint8_t redraw;          /* the system wanted some of one that is not on the display yet */
static uint8_t again;           /* the system drew over a GIF, or a piece of it is missing: it has to start again */
static uint8_t tries;           /* so often the storage did not answer */
static uint8_t menu;            /* the options are open */
static uint8_t bars;            /* name, number and signs are over the picture */
static uint8_t news;            /* what they say has changed; 2: all of the display has */
static uint8_t slides, fresh_round, once; /* the slideshow: goes on; begins; ends after the last photo */
static uint8_t lie;             /* how the photos lie as the player is held (turned.h) */
static uint8_t by_hand;         /* none turns with the player: 1 = somebody has turned one, until all are on show; 2 = this one becomes the wallpaper */
static uint8_t walls;           /* the wallpaper (photo_light.h): 1 = this photo is to be it, 2 = not any more, or that has just been seen to */
static uint8_t walled;          /* it is: 1, that could not be written: 2, not known: 3 */
static uint8_t skipped;         /* so many files it could not show, one after the other */
static uint8_t settled;         /* there is nothing more to be made ahead */
static uint8_t left;            /* so many rows of the display, up to its lower edge, are to be drawn once more; in the grid see redo() */
static uint32_t load_t, shown_t, bars_t, view_t, slide_t;
static uint8_t why;             /* it cannot be shown: one of these. photo_room.h has the page that says so. SONG: not beside this one; LARGE: never. The
	* grid has the same words for these two */
enum { DAMAGED = 1, RARE, PRINTING, UNKNOWN, SILENT, SONG, REASONS = SONG, LARGE = SONG + REASONS };
static uint8_t hushed, still;   /* the song waits, as a photo needs its memory; and that is still on show. hushed = 3: the program ends when the song goes on.
	* It would open its own screen if the program had ended before */

static uint16_t full_w, full_h; /* of the picture in the file that is open */
static uint8_t exif_o;          /* how the camera was held: 4 = rows become columns, then 1 = right to left, 2 = upside down */
static uint16_t day;            /* when it was taken, as folders have it; 0 = not known */
static uint8_t turns[3];        /* and quarters to the right since: for tall pictures, for wide ones, for the one that is opened while its size is not known */
static uint8_t nearer;          /* enlarged so many times to double size, */
static uint32_t mid[2];         /* and what is in the middle then, 65536ths */
static uint8_t lit;             /* the light of the photo on show is known (glow) */
#define SHADE 34                /* so many rows at both ends get darker under the bars; */
static uint8_t beside_gif;      /* but only these if it is a GIF: it would have to begin again if something were drawn over it */
#ifndef KEY_Y
#define KEY_Y 141               /* the signs of the buttons */
#endif

static void fail(int what);
static void show_all(void);
static void close(void);
SHARED static void open_file(void);
SHARED static void start_over(void);

/* ---------- the folder and the file ---------- */

#define WHERE 40
static uint32_t where[WHERE];   /* of the photos number first + 1, first + 2 and so on, in the order of their names: where their entries are in the folder */
static uint16_t first, places, middle; /* middle: the folder was looked through around this one */
static uint16_t laid;           /* so many photos there were when the grid was laid out last */
static uint8_t merged;          /* they are those of all places for photos (source() in library.h) as one folder: the lowest bits of where[] say which. */
static uint32_t seen;           /* store_rev, when they were counted */
static int nth, photos;         /* the one on show, or chosen, is number so much of so many, from 1 on; 0 = not known yet */
static int way = 1;             /* one goes on to the next ones, or back */

static DIR folder;
static FIL file;
static uint8_t is_open, failed; /* failed: the storage did not answer */
static uint8_t away;            /* the file is not that of the photo on show, but of one beside it */

#include "photo_copy.h"

#ifndef SIM
extern uint8_t photos_part[], photos_shared[], photos_end[];
__attribute__((noinline)) static uint32_t bring(char which, uint8_t *to, uint8_t *end)
{
	static char name[] = "NOCPHOT0APP";
	name[7] = which;
	return load(name, to, (uint32_t)(end - to));
}
#endif

static int part(int which)
{
	if (part_in == which + 1)
		return 1;
	part_in = 0;
	player_fill();
#ifdef SIM
	sim_must(!at_work, "a part of Photos goes while it is at work");
#else
	static uint8_t gone; /* what they share */
	if (gone && which != PNG && !bring('S', photos_shared, photos_part))
		return 0;
	gone = which == PNG;
	if (!bring((char)('0' + which), gone ? photos_shared : photos_part, photos_end))
		return 0;
	player_fill();
#endif
	part_in = (uint8_t)(which + 1);
	return 1;
}

static UINT get(uint32_t at, void *to, UINT n)
{
	UINT got = 0;
	if (f_lseek(&file, at) != FR_OK || f_read(&file, to, n, &got) != FR_OK) {
		failed = 1;
		got = 0;
	}
	player_fill();
	return got;
}

/* By how many quarters to the right the photo on show is turned */
static __attribute__((noinline)) uint8_t *quarters(void) { return turns + (it.w ? (uint32_t)(it.h - it.w) >> 31 ^ it.held >> 2 : 2); }

#include "photo_head.h"
#define PLACES (j.nscan == 1 && now.h == now.th)
#include "jpeg_data.h"
PART(JPEG) static int jpeg_step(uint32_t t0)
{
	if (!cut.by)
		return jpeg_work(t0);
	trim();
	return 0;
}
#include "photo_bmp.h"
#include "photo_gif.h"
#define BORROWS ALSO(ROOM)
#include "borrow.h"
#include "photo_png.h"
#include "photo_room.h"

static char *path(void) /* scratch has not enough room for the longest */
{
	lost = 1;
	path_join((char *)strip, file_dir, file_name);
	return (char *)strip;
}

static void close(void)
{
	if (is_open)
		f_close(&file);
	is_open = 0;
}

SHARED static const char *dir_of(uint32_t at) { return merged ? source(PHOTOS, (int)(at & 31)) : file_dir; }

/* The entry of photo number n, by its place, which takes no time in a folder with a thousand of them: it is in fno then, and `folder` stands
 * behind it. 0 = its place is not known. If it is the one on show its name goes to file_name. */
SHARED static int entry_of(int n)
{
	SHARED_HERE();
	uint32_t i = (uint32_t)(n - 1 - first), at = i < places ? where[i] : 0;
	if (i >= places || f_opendir(&folder, dir_of(at)) != FR_OK || f_goto(&folder, at & ~31u) != FR_OK || !next_entry(&folder, PHOTOS))
		return 0;
	if (n == nth) {
		strcpy(file_name, fno.fname);
		if (merged)
			strcpy(file_dir, dir_of(at));
	}
	return 1;
}

/* The file of the photo on show, or that of another one whose small picture is to be made; by its name as long as its place is not known. */
SHARED static void open_file(void)
{
	SHARED_HERE();
	int n = aside ? aside : nth;
	close();
	away = n != nth;
	if (entry_of(n))
		is_open = (uint8_t)f_found(&folder, &file);
	if (!is_open && !away)
		is_open = f_open(&file, path(), FA_READ) == FR_OK;
	failed = !is_open;
}

/* A number for the photo on show: by that the options know it again in the file of the wallpaper */
SHARED static uint32_t wall_of(void)
{
	uint32_t id;
	__builtin_memcpy(&id, &it, 4); /* its size */
	for (const char *p = file_name; *p;)
		id = id * 31 + (uint8_t)*p++;
	return id | 1;
}

/* Where that lies: path begins with 1: for the player's own storage. 0 = nothing can be written */
static ALWAYS const char *goes_to(const char *path) { return can_write(CARD) ? path + 2 : can_write(OWN) ? path : 0; }

/* On the display, if the photo lies as o (see exif_o): to the next pixel of a row of it, and to the next row */
static ALWAYS void lies_as(int o)
{
	int dx = o & 1 ? -1 : 1, dy = o & 2 ? -LCD_W : LCD_W;
	spot[1] = o & 4 ? dy : dx;
	spot[2] = o & 4 ? dx : dy;
}

/* It is read from its beginning; what is on the display stays. */
SHARED static void start_over(void)
{
	SHARED_HERE();
	if (!is_full(&now)) /* how the rest of it was to be made is forgotten, too */
		now.n = 0;
	small = listed = exif_o = 0;
	day = 0;
	thumb = 0;
	memset(&j, 0, sizeof(j));
	stage = HEAD;
}

/* ---------- on the display ---------- */

static void scene(void);

/* Rows of the display. The title line belongs to the system, too: all of it. Below it each strip ends where a row of blocks of the photo does, if it
 * has the size of its copy: none of them is unpacked twice then. The options and the page about a photo have the ground of the system. */
static void draw(int y, int end)
{
	int from = spot[0] / LCD_W + (spot[1] == -LCD_W || spot[2] == -LCD_W), page = menu || why || many;
	if (!y || page)
		app_draw(y, page ? end - y : HDR_H);
	if (page)
		return;
	for (int next = y ? y : HDR_H; (y = next) < end;) {
		next += STRIP_H - (now.tw == view.tw ? (y + STRIP_H - from) & 7 : 0);
		gfx_paint(scene, y, (next < end ? next : end) - y);
	}
}

static void show_all(void)
{
	redraw = news = 0;
	if (!shown)
		shown_t = slide_t = clock_ms();
	shown = 1;
	draw(0, LCD_H);
}

static uint32_t under_t; /* what lies under the bars was up to date then */
static void show_bars(void)
{
	under_t = clock_ms();
	int high = it.anim ? beside_gif : SHADE;
	news = 0;
	draw(0, high);
	draw(LCD_H - high, LCD_H);
}

/* What is not on the display yet, though it should be */
static void show_news(void)
{
	if (news > 1)
		show_all();
	else if (news)
		show_bars();
}

static void fail(int what)
{
	if (failed) /* that says nothing about the file: it is read once more */
		return;
	stage = aside ? KEEP : DONE;
	if (aside) { /* that is kept instead of its small picture */
		now.level = (uint8_t)what;
		now.w = 0;
	} else {
		why = (uint8_t)what;
		news = 2;
	}
}

/* Rows of the view that are new go to the display. */
static void show_rows(int from, int to)
{
	if (from >= to)
		return;
	set_area(0, from, view.w, to);
	int y = area.y0, end = area.y1, edge = bars ? SHADE : 0; /* what lies under the bars follows: they are not in memory now */
	if (y < HDR_H && !bars) { /* the title line belongs to the system, too: all of it */
		app_draw(0, HDR_H);
		edge = HDR_H;
	}
	y = y < edge ? edge : y;
	end = bars && end > LCD_H - SHADE ? LCD_H - SHADE : end;
	gfx_box(scene, area.x0, y, area.x1 - area.x0, end - y);
}

/* Is all there that can be seen of the photo on show? */
static int is_complete(void) { return stage == DONE || aside || (stage == FOLDER && then == DONE); }

/* A slideshow: so many seconds for each photo */
static ALWAYS uint32_t seconds(void) { return 0x031e0a05u >> (set.photos & 3) * 8 & 255; }

#include "photo_menu.h"
#include "photo_view.h"
#include "photo_grid.h"
#include "photo_light.h"

static void scene(void)
{
	lost = 1;
	if (many) {
		if (part(GRID))
			grid_scene();
		return;
	}
	if (menu || why) {
		if (part(menu ? MENU : ROOM))
			menu ? menu_scene() : why_scene();
		return;
	}
	if (!shown)
		redraw = 1;
	find_sight();
	int inside = sight[0][0] >= 0 && sight[0][1] <= view.w && sight[1][0] >= 0 && sight[1][1] <= view.h;
	g_rect(0, 0, LCD_W, LCD_H, g_mix(T->bg2, T->surface, 8)); /* what is still to come: as among all of them */
	if (it.anim) {
		if (sight[0][0] < view.w && sight[0][1] > 0 && sight[1][0] < view.h && sight[1][1] > 0) {
			again = 1;
			stage = stage == DONE ? WORK : stage;
		}
	} else {
		show(&was);
		if (!aside && (is_whole(&now) || now.tw <= view.tw || !was.n)) /* a part of the enlarged photo is of no use any more when all of it is to be seen */
			show(&now);
	}
	if ((!inside || (bars && (nearer || g_y0 < SHADE || g_y1 > LCD_H - SHADE))) && part(VIEW))
		around();
}

/* ---------- reading ---------- */

/* Eight rows are complete, or what comes before them. */
static void unit_done(void)
{
	static uint8_t level; /* of the title line */
	int y = unit * 8, more = y + 8 < now.h;
	if (y >= 0 && !seal())
		return;
	unit++;
	fresh = 1;
	tries = 0;
	if (y >= 0 && shown && !aside && !menu) {
		sight[1][0] = 0;
		sight[1][1] = view.h;
		measure(&now);
		show_rows(edge(1, (now.y + y) << 16), edge(1, (now.y + y + 8) << 16));
		if (now.level != level && !bars) /* the system may ask for that line at any time: it is to look the same then */
			app_draw(0, HDR_H);
		level = now.level;
	}
	lost = 1;
	if (!more) {
		stage = aside ? KEEP : NEXT;
		if (!aside) {
			left = shown ? LCD_H : 0; /* its light is known now, and rows that were drawn before all of it became coarser are to look as they will later */
			if (is_whole(&now) && part(VIEW))
				take_light(&now);
			if (!nearer)
				was.n = 0;
		}
	}
	if (bars && !aside && clock_ms() - under_t > 500)
		news |= 1;
}

/* One step further: 0 = there is nothing left to do, or not now. */
static int step(void)
{
	static const uint8_t needs[] = { [DONE] = MENU, [PLAN] = ROOM, [KEEP] = MENU, [OTHER] = MORE, [CHUNKS] = ROOM, [FOLDER] = MENU, [GO] = VIEW,
		[MEET] = VIEW, [LAY] = GRID, [FILL] = LIGHT, [SAVE] = LIGHT }; /* the others: HEADS */
	static void (*const work[])(void) = { [HEADS] = heads, [MORE] = other_kind, [MENU] = later, [VIEW] = next_view, [GRID] = grid_work,
		[ROOM] = room_work, [LIGHT] = light_work };
	int r = 0, which = cut.by ? stage == WORK && kind != PNG ? kind : ROOM : many && (left || stage == DONE || stage == KEEP) ? GRID : stage == WORK ? kind :
		needs[stage]; /* cut: whichever has the data of the file does that, too, but for PNG: there is no room */
	if (left && !many) {
		draw(LCD_H - left, LCD_H + 40 - left);
		left -= 40;
		return 1;
	}
	if (stage == DONE && settled && !left)
		return 0;
	if (failed && ++tries < 4 && part(ROOM)) { /* the file has to be opened again: perhaps it was only a moment */
		once_more();
		return 1;
	}
	if (failed || !part(which)) {
		failed = 0;
		fail(SILENT);
	} else if (stage != WORK || which != kind) {
		work[which]();
		if (failed)
			return 1;
	} else {
		static uint32_t mark; /* the beginning of the rows, as they were left */
		uint32_t is;
		__builtin_memcpy(&is, strip, sizeof(is));
		if (is != mark) /* somebody else had that memory meanwhile: the words of a song come through it, too */
			lost = 1;
		r = lost == WAITS && !cut.by ? 1 : kind == JPEG ? jpeg_step(cycles()) : kind == PNG ? png_work(cycles()) : more_work(cycles());
		__builtin_memcpy(&mark, strip, sizeof(mark));
		if (failed)
			return 1;
		if (r < 0)
			fail(DAMAGED);
		else if (r == 1)
			unit_done();
		else if (r == 4 && part(VIEW))
			show_around();
	}
	if (shown || !slides)
		show_news();
	return r != 3;
}

/* ---------- the program ---------- */

static int open(void)
{
	if (part(ROOM))
		first_of_all();
	if (part(MENU))
		first_pass();
	return 1;
}

/* Without the part that knows what to do, only Back does something. */
static int key(int k)
{
	int here = many ? GRID : menu ? MENU : why == SONG && k == KEY_PLAY ? ROOM : VIEW, what = k != KEY_BACK;
	if (part(here))
		what = many ? grid_key(k) : menu ? menu_key(k) : here == ROOM ? song_waits() : photo_key(k);
	if (what == ACTION + DELETE)
		app_say(cannot);
	else if (what > 1 && !keys_again && part(VIEW)) /* VOL held turns it once */
		what = do_it(what);
	if (what)
		show_news();
	return what;
}

/* The program ends. */
static void leave(void)
{
	if (part(ROOM))
		the_end();
}

/* The title has been there for two seconds: it goes, but not while rows of a photo are in the strip, as they would go with it. The light of a GIF
 * is added up there, and has to be known first. 1 = it has gone */
static int title_goes(void)
{
	if (!bars || (int)(clock_ms() - bars_t) <= 2000 || why || (it.anim ? !lit : stage == WORK && !fresh && unit >= 0))
		return 0;
	bars = 0;
	if (nearer) /* two of its arrows are half way up */
		left = LCD_H;
	else
		show_bars();
	return 1;
}

static void tick(void)
{
	uint32_t t0 = cycles(), t = clock_ms();
	if (seen != store_rev && (many || is_complete()) && part(MENU))
		count_again();
	if (menu && walls < 2)
		return;
	int to = turned(lie);
	if (to != lie && !by_hand && part(VIEW)) /* at any moment, as with the button */
		held(to);
	keys_seek = 2;
	if (redraw)
		show_all();
	if (hushed > still && part(ROOM))
		song_back();
	if (!title_goes() && (stage != READY || t - view_t > 250))
		while (step() && !title_goes() && cycles() - t0 < 20 * 96000)
			wdt_feed();
	t = clock_ms();
	if (!slides)
		return;
	app_awake();
	int late = why && !shown ? 0 : (int)(t - slide_t); /* one that cannot be shown is skipped at once */
	if (late < 0 || !(is_complete() || it.anim || late > 5000) || !part(LIGHT))
		return;
	slide();
	show_news(); /* the next photo, or that it is over */
}

APP_HEAD app_photos = { APP_MAGIC, open, scene, key, tick, leave, 0, 0, 1 };
#ifdef SIM
/* While a photo is being made there may be more on the display than in memory: it is sharp there, and what is left of it for the time being is
 * soft. At the end all of it is drawn once more. */
int sim_photo_waits(void) { return !many && !is_complete(); }
#endif
