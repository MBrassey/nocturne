/* Files: both storages, what is in them, and the choice of what to do with it. See files.h.
 *
 * The program is larger than its place in memory. Two parts of it take turns there, behind what is always needed: one for the pages of the
 * storages, one for those of folders. They do not know each other: the linker makes sure. */
#include "files.h"
#include "bits.h"
#include "fileui.h"
#include "filecount.h"
#include "keys.h"
#include "player.h"
#include "codec.h"
#include "diskio.h"
#include "sd.h"
#include "nand.h"
#include "tapes.h"
#include "alarm.h"
#include "load.h"

enum { DISKS, FOLDER };
#ifdef SIM
void sim_must(int ok, const char *what);
int sim_part(void);
#define PART(which) __attribute__((noinline))
#define ALSO(which)
#define CONST(which)
#define HERE(which) sim_must(part_in == which + 1, "a part of Files that is not there")
#define ENDS() sim_must(app_busy == APP_OVER, "a page of Files whose part is not there")
#else
#define PART(which) __attribute__((noinline, section(".files_" #which))) /* a function that others call, */
#define ALSO(which) __attribute__((section(".files_" #which)))           /* one for the part itself, */
#define CONST(which) __attribute__((section(".files_" #which "_const"))) /* and its tables */
#define HERE(which) (void)0
#define ENDS() (void)0
#endif
static uint8_t part_in; /* the one that is there, + 1 */

/* 0 = it cannot be read: the program ends. */
static int need(int which)
{
	if (part_in == which + 1)
		return 1;
	part_in = 0;
	player_fill();
#ifdef SIM
	int ok = sim_part();
#else
	extern uint8_t files_part[], __files_part_most[];
	static char name[] = "NOCFILE0APP";
	name[7] = (char)('0' + which);
	int ok = load(name, files_part, (uint32_t)__files_part_most) != 0;
#endif
	player_fill();
	if (ok) {
		part_in = (uint8_t)(which + 1);
	} else {
		app_next = 0;
		app_busy = APP_OVER;
		app_say("Can't open: try again");
	}
	return ok;
}

enum { FIRST, STORE, LIST, MENU };
static uint8_t page, store; /* what is on show, and the storage it is about */
static uint8_t direct;      /* the page of a storage was opened from outside: Back leads there */
static uint8_t leave;       /* another program is next */
static uint8_t picking;     /* where to: 1 + JOB_COPY or JOB_MOVE */
static int top, cur;        /* the first row to be seen; the one in the list behind a menu */
static uint32_t still_t, seen_rev;
static uint8_t fresh;       /* all of it is to be drawn */
static int wide;            /* the name chosen does not fit, and scrolls */

/* ---------- the storages ---------- */

static struct place {
	FATFS *fs;          /* 0: nothing here can be read */
	uint32_t all;       /* clusters */
	struct count n;     /* how many of them are in use */
	uint32_t errors;    /* sd_errors when this was looked at first: any more are this card's */
	int shown;          /* what the ring shows, 4096 = full */
	uint8_t in, bad;    /* a card is in; reading it fails */
} place[STORES];
static char card_name[36]; /* that somebody gave it, or "" */

/* It is an entry of its own in the root folder, one of the first: of the first cluster, if that is short. */
static ALSO(DISKS) void read_name(const FATFS *fs, uint32_t at)
{
	const uint8_t *e = (const uint8_t *)strip;
	uint32_t n = fs->csize < 4 ? fs->csize : 4;
	const uint8_t *end = e + n * 512;
	WCHAR s[11];
	int x = fs->fs_type == FS_EXFAT;
	if (disk_read(CARD, (BYTE *)strip, at, n) != RES_OK)
		return;
	while (e < end && *e && (x ? *e != 0x83 : *e == 0xe5 || (e[11] & 0x1f) != 8))
		e += 32;
	if (e == end || !*e)
		return;
	for (int i = 0; i < 11; i++)
		s[i] = !x ? ff_oem2uni(e[i], FF_CODE_PAGE) : i < e[1] ? ((const WCHAR *)e)[1 + i] : 0;
	text_of(card_name, sizeof(card_name), 1, (uint8_t *)s, sizeof(s));
	for (char *p = card_name + strlen(card_name); p > card_name && p[-1] == ' '; )
		*--p = 0;
}

static PART(DISKS) void look(int s)
{
	HERE(DISKS);
	struct place *p = &place[s];
	int was = p->shown;
	DIR d;
	memset(p, 0, sizeof(*p));
	if (s == CARD)
		card_name[0] = 0;
	p->errors = sd_errors;
	p->in = s == OWN || disk_card();
	if (!p->in || !HAS(s) || f_opendir(&d, s ? "1:/" : "/") != FR_OK)
		return;
	FATFS *fs = p->fs = d.obj.fs;
	p->shown = was;
	if (s == CARD)
		read_name(fs, d.sect);
	p->all = fs->n_fatent - 2;
	count_begin(fs, &p->n);
	if (fs->free_clst <= p->all && (fs->fs_type != FS_FAT32 || fs->free_clst > p->all / 64)) { /* that it is nearly full may be long ago */
		p->n.used = p->all - fs->free_clst;
		p->n.at = p->n.end;
	}
}

/* Counts on for a moment, if the file system does not know itself how much of it is in use. */
static void count(struct place *p)
{
	if (!count_on(p->fs, &p->n)) {
		p->bad = 1;
		p->n.end = p->n.at;
	}
}

/* Something was cut short on one of them: filejob.c puts it in order first. */
static PART(DISKS) void look_after(void)
{
	HERE(DISKS);
	for (int s = 0; s < STORES; s++)
		if (place[s].fs && !tape_on && disk_read((BYTE)s, (BYTE *)strip, note_at(place[s].fs), 1) == RES_OK && le32((const uint8_t *)strip) == FILES_BUSY) {
			app_page = JOB_MEND_HERE;
			app_next = NEXT_APPS(APP_FILEJOB, APP_FILES);
			app_busy = APP_OVER;
		}
}

static uint64_t bytes(const struct place *p, uint32_t clusters) { return (uint64_t)clusters * p->fs->csize * p->fs->ssize; }
static int share(const struct place *p) { return p->fs && p->all ? (int)((uint64_t)p->n.used * 4096 / p->all) : 0; }

static const char *title(int s) { return s ? "Built-in" : "SD card"; }
static int writable(int s) { return place[s].fs && can_write(s); }

/* What there is to say about it: a word or two, and how much is free or what is wrong (1), or why nothing can be put there (2) */
static char kind[20], line[32], whole[12], left[20];
static ALSO(DISKS) int about(int s)
{
	static const char system[][6] CONST(DISKS) = { "", "FAT12", "FAT16", "FAT32", "exFAT" };
	struct place *p = &place[s];
	if (!p->in) {
		strcpy(kind, "No card");
		strcpy(line, "Put one in");
		return 0;
	}
	if (!p->fs) {
		amount(kind, (uint64_t)(s ? nand_sectors : sd_sectors) * 512);
		strcpy(line, "Can't be read");
		return 1;
	}
	if (picking && !writable(s)) {
		strcpy(kind, s ? "Only a computer" : sd_locked ? "It is locked and" : "It is damaged and");
		strcpy(line, s ? "can copy to it" : "can't be changed");
		return 2;
	}
	strcpy(kind, system[p->fs->fs_type]);
	amount(whole, bytes(p, p->all));
	amount(left, bytes(p, p->all - p->n.used));
	strcpy(line, left);
	char *unit = strchr(line, ' ');
	if (!strcmp(unit, strchr(whole, ' '))) /* 1.4 of 32 GB, but 820 MB */
		append(strcpy(unit, " of "), whole);
	append(line, " free");
	append(left, " free");
	if (p->n.at < p->n.end)
		strcpy(line, strcpy(left, "Counting..."));
	if (p->bad || (!writable(s) && s == CARD)) { /* there is nothing wrong with a player that only reads its own */
		strcpy(line, p->bad ? "Parts can't be read" : "Can't be changed");
		return 1;
	}
	return 0;
}

/* ---------- what is in a folder ---------- */

/* An entry: its kind, its place in the folder (divided by 32), its size in short, its date, its name. The entries fill the pool from the
 * front; their order, two bytes each, from the back. Of a folder with more than that the ones around a certain one are
 * there, and moving past either end reads it again. */
#define POOL 11700
enum { KIND, PLACE, SIZE = PLACE + 3, DATE_AT = SIZE + 2, NAME = DATE_AT + 2 };
enum { A_FILE = 1, HIDDEN = 2 }; /* KIND */
static uint16_t pool[POOL / 2];
static uint32_t used;
static int n, before, after;    /* entries here, and how many come before and after them */
static BRIEF char low[NAME + 256], high[NAME + 256]; /* the nearest of those */
static BRIEF char want[NAME + 256]; /* the entry it is about, or something like it: read_folder() comes next */
static char path[256];          /* the folder */
static WORD volume;             /* the storage it was read from, as long as that is not started anew */
static int damaged;             /* it could not be read to its end */
static uint32_t from, from_card; /* place of what is to be copied or moved, and sd_id then; its kind */
static int from_kind;
static int items;               /* in the folder chosen: how many so far, or -1 */
static DIR inside;              /* it, while they are counted */
static char inner[5][40];       /* below a short list: the first names in there, or what the file chosen is and from when */
static int inners;
static const struct icon *inner_sign;

static char *ent(int i) { return (char *)pool + pool[POOL / 2 - 1 - i]; }
static uint32_t length(const char *e) { return NAME + strlen(e + NAME) + 1; }
static uint32_t place_of(const char *e) { return ((uint32_t)(uint8_t)e[PLACE] | (uint32_t)(uint8_t)e[PLACE + 1] << 8 | (uint32_t)(uint8_t)e[PLACE + 2] << 16) * 32; }

/* folders first */
static ALSO(FOLDER) int cmp(const char *a, const char *b)
{
	int d = (a[KIND] & A_FILE) - (b[KIND] & A_FILE);
	if (!d)
		d = name_cmp(a + NAME, b + NAME);
	return d ? d : memcmp(a + PLACE, b + PLACE, 3);
}

/* Entry i is one of those beyond the end from now on. */
static ALSO(FOLDER) void drop(int i, char *limit)
{
	char *e = ent(i);
	uint32_t at = (uint32_t)(e - (char *)pool), len = length(e);
	memcpy(limit, e, len);
	used -= len;
	n--;
	memmove(e, e + len, used - at);
	for (int j = 0; j < n; j++) {
		uint16_t *x = &pool[POOL / 2 - 1 - j];
		if (j >= i)
			*x = x[-1];
		if (*x > at)
			*x = (uint16_t)(*x - len);
	}
}

static ALSO(FOLDER) void add(const char *e, uint32_t len)
{
	int lo = 0, hi = n;
	memcpy((char *)pool + used, e, len);
	while (lo < hi) {
		int m = (lo + hi) / 2;
		if (cmp(e, ent(m)) < 0)
			hi = m;
		else
			lo = m + 1;
	}
	uint16_t *x = &pool[POOL / 2 - 1 - lo];
	memmove(&pool[POOL / 2 - 1 - n], &pool[POOL / 2 - n], (size_t)(n - lo) * 2);
	*x = (uint16_t)used;
	used += len;
	n++;
}

/* fno as an entry */
static ALSO(FOLDER) uint32_t make(char *e, uint32_t place)
{
	uint64_t size = fno.fsize;
	uint32_t ten = 0;
	for (; size > 999; ten++)
		size = (size + 5) / 10;
	size |= ten << 10;
	e[KIND] = (char)((fno.fattrib & AM_DIR ? 0 : A_FILE) | (fno.fattrib & (AM_HID | AM_SYS) || fno.fname[0] == '.' ? HIDDEN : 0));
	memcpy(e + PLACE, &place, 3);
	memcpy(e + SIZE, &size, 2);
	memcpy(e + DATE_AT, &fno.fdate, 2);
	strcpy(e + NAME, fno.fname);
	return length(e);
}

/* What can be opened: a folder, or a file for the player or one of the programs. Returns 1 + its kind, or 0 */
static int opens(const char *e)
{
	for (int k = MUSIC; k < KINDS; k++)
		if (!(e[KIND] & A_FILE) || is_kind(k == MUSIC ? music_in(path) : k, e + NAME))
			return 1 + k;
	return 0;
}

static ALSO(FOLDER) uint64_t size_of(const char *e)
{
	uint32_t v = (uint8_t)e[SIZE] | (uint32_t)(uint8_t)e[SIZE + 1] << 8;
	uint64_t size = v & 1023;
	for (v >>= 10; v; v--)
		size *= 10;
	return size;
}

/* Is fno to be seen? Not what this system keeps for itself, nor a computer. at: 1 = at the top of the player's own storage, where the maker's
 * system has left its lists; 2 = and the folder beside them has nothing in it. */
static const char beside[] CONST(FOLDER) = "1:/Customize Playlist";
static ALSO(FOLDER) int shown(int at)
{
	const char *name = fno.fname, *dot = strrchr(name, '.');
	return !is_own(name) && !among("System Volume Information\0" "$RECYCLE.BIN\0" "FOUND.00\0" ".Trash\0" ".Spotlight-V100\0" ".fseventsd\0" "._\0", name)
		&& !(at && dot && same_name(dot, ".LIB")) && !(at > 1 && same_name(name, beside + 3));
}

/* Reads the folder. The row to be chosen is that of `want`, or of what comes in its place. */
static PART(FOLDER) void read_folder(void)
{
	HERE(FOLDER);
	static BRIEF char e[NAME + 256];
	int below = 0; /* how many of them come before that one */
	uint32_t seen = 0;
	DIR d;
	int at = strcmp(path, "1:/") ? 0 : f_opendir(&d, beside) == FR_OK && f_readdir(&d, &fno) == FR_OK && !fno.fname[0] ? 2 : 1;
	FRESULT r = HAS(store) ? f_opendir(&d, path) : FR_NOT_READY;
	volume = r == FR_OK ? d.obj.id : 0;
	n = before = after = 0;
	used = 0;
	while (r == FR_OK && (r = f_readdir(&d, &fno)) == FR_OK && fno.fname[0]) {
		wdt_feed();
		player_fill();
		if (++seen == 1000)
			ui_message_now("Reading...");
		if (!shown(at) || (picking && !(fno.fattrib & AM_DIR))) /* where to? Into a folder */
			continue;
		uint32_t len = make(e, f_place(&d) / 32);
		if (before && cmp(e, low) < 0) {
			before++;
			continue;
		}
		if (after && cmp(e, high) > 0) {
			after++;
			continue;
		}
		int out = 0;
		while (!out && used + len + 2 * (uint32_t)(n + 1) > sizeof(pool)) { /* the end that is further from it makes room */
			if (below > n - below) {
				drop(0, low);
				before++;
				below--;
				if (cmp(e, low) < 0)
					out = ++before;
			} else {
				drop(n - 1, high);
				after++;
				if (cmp(e, high) > 0)
					out = ++after;
			}
		}
		if (out)
			continue;
		below += cmp(e, want) < 0;
		add(e, len);
	}
	damaged = r != FR_OK;
	seen_rev = store_rev;
	rows = n + (picking != 0);
	sel = below < n ? below : n - 1;
	sel = sel < 0 || (picking && !want[NAME]) ? 0 : sel + (picking != 0);
	items = -1;
	inners = 0;
}

/* `want` stands for a folder or file of this name */
static void wanted(int kind, const char *name)
{
	want[KIND] = (char)kind;
	memset(want + PLACE, 0, 3);
	strcpy(want + NAME, name);
}

/* ---------- drawing ---------- */

static const char only_computer[] = "Only a computer can change it: Settings, Storage, Copy files";

/* All of it, as soon as whoever is at work has finished: the part that draws it may be another one. */
static void redraw(void)
{
	glide = ui_scroll = 0;
	still_t = clock_ms();
	fresh = 1;
}

static int part_of_page(void) { return page < LIST ? DISKS : FOLDER; }

/* What is below a short list is to come with it. */
static void look_inside(void);
static void complete(void)
{
	if (page == LIST && rows && rows < 5)
		look_inside();
}

static void draw_fresh(void)
{
	if (!fresh || app_busy == APP_OVER || !need(part_of_page()))
		return;
	fresh = 0;
	complete();
	app_draw(0, LCD_H);
}

/* on: 1 = it is the one chosen, -1 = it is hidden from most eyes, and pale */
static void row(int y, const struct icon *icon, int own, const char *text, int on)
{
	uint16_t back = on > 0 ? T->sel : g_mix(T->bg, T->bg2, y / 10), c = on > 0 ? T->sel_text : icon == &s_bin ? T->rec : T->accent, t = on > 0 ? T->sel_text : T->text;
	if (!g_hit(y, 21))
		return;
	if (on < 0) {
		c = g_mix(back, c, 8);
		t = g_mix(back, t, 8);
	}
	if (icon)
		g_icon(icon, 11, y + 4, c);
	else
		own_icon(own, 11, y + 4, c, back);
	int cut = ui_text(&f_body, 27, y + 2, 89, text, t, on > 0);
	if (on > 0)
		wide = cut;
}

/* y of row i of what can be chosen */
static int place_y(int i) { return page == LIST ? ROW_Y0 + (i - top) * ROW_H : row_y(i); }

static ALSO(FOLDER) void entry(int y, int i, int on)
{
	static const struct icon *const known[1 + KINDS] CONST(FOLDER) = { 0, 0, &s_photo, &s_video, &s_book };
	const char *e = ent(i);
	int k = opens(e);
	const struct icon *icon = !(e[KIND] & A_FILE) ? &s_folder : k == 1 + MUSIC && !player_supported(e + NAME) ? &s_list : known[k];
	row(y, icon, k ? SIGN_SONG : SIGN_PAGE, e + NAME, on ? 1 : -(e[KIND] & HIDDEN));
}

/* the line at the bottom, with the key that shows more */
static void footer(const char *left)
{
	g_text(&f_body, g_width(&f_body, left) > 60 ? 3 : 8, 142, left, T->dim); /* "3000 inside" needs all the room there is */
	ui_button(-3, KEY_Y, &k_next, "Menu");
}

/* What there is to know about the row chosen, below a list that leaves room for it */
static ALSO(FOLDER) void preview(void)
{
	int y = place_y(rows), left = 138 - y, most = left / 16, k = inners < most ? inners : most, sign, apart;
	if (!rows || rows > 4 || !k)
		return;
	left -= 16 * k;
	sign = left >= 32; /* there is room for it, too */
	left -= sign * 32;
	apart = left > 2 * k + 3 ? 18 : 16;
	left -= (apart - 16) * k;
	y += left / (2 + sign) - (sign || left > 8 ? 2 : 0); /* what is above a letter or a sign in its own picture is empty, too */
	if (sign) {
		big_sign(y, inner_sign);
		y += 32 + left / 3;
	}
	for (int i = 0; i < k; i++) {
		int w = g_width(&f_body, inner[i]);
		ui_text(&f_body, w < 112 ? (LCD_W - w) / 2 : 8, y + i * apart, 112, inner[i], T->dim, 0);
	}
}

static PART(FOLDER) void scene_folder(void)
{
	HERE(FOLDER);
	const char *name = strrchr(path, '/') + 1;
	int here = sel - (picking != 0);
	char s[32];
	ui_status(*name ? name : title(store), T->dim);
	if (!n && !picking)
		tell(18, 136, &i_folder, damaged ? "Can't be read" : "Empty", damaged ? "Check the card. Copy what you can." :
		     writable(store) ? "Choose files in another folder: Menu, Copy to..." : only_computer);
	if (rows)
		ui_mark(place_y(sel) - glide);
	for (int i = top; i < rows && i < top + 5; i++) {
		if (picking && !i)
			row(place_y(i), &s_check, 0, picking == 1 + JOB_COPY ? "Copy here" : "Move here", i == sel);
		else
			entry(place_y(i), i - (picking != 0), i == sel);
	}
	preview();
	scroll_bar(before + top, 5, before + n + after + (picking != 0));
	g_rect(8, 138, LCD_W - 16, 1, T->line);
	s[0] = 0;
	if (picking || !n) { /* which storage this is, too: the other one may have a folder of the same name */
		const struct place *p = &place[store];
		strcpy(s, title(store));
		append(s, ": ");
		if (p->n.at < p->n.end)
			append(s, "Counting...");
		else
			amount(s + strlen(s), bytes(p, p->all - p->n.used));
		ui_center(142, &f_body, p->n.at < p->n.end ? s : append(s, " free"), T->dim);
		return;
	}
	if (ent(here)[KIND] & A_FILE) {
		amount(s, size_of(ent(here)));
	} else if (items >= 0) { /* in the one chosen, not in this one */
		num_str(s, (uint32_t)items);
		strcpy(items ? s + strlen(s) : s, !items ? "Empty" : items > 9999 ? "" : " inside");
	}
	footer(s);
}

enum { FULL = 4076 }; /* 99.5 percent */
static ALSO(DISKS) int counted(const struct place *p) { return p->fs && p->n.at == p->n.end; }

static ALSO(DISKS) void gauge(int x, int y, int r, int w, int s, int on, uint16_t none)
{
	struct place *p = &place[s];
	uint16_t c = on ? T->sel_text : T->text;
	int full = p->shown > 3890 && !on;
	char t[8];
	ring(x, y, r, w, p->shown, none, full ? T->rec : on ? c : T->accent, full ? T->rec : on ? c : T->glow);
	if (r > 20 && counted(p)) { /* what is free stands beside it, so a number alone could be that */
		percent(t, p->shown);
		if (p->shown < FULL)
			g_text(&f_body, x - g_width(&f_body, t) / 2, y - 13, t, c);
		g_text(&f_body, x - g_width(&f_body, "full") / 2, y - (p->shown < FULL ? 1 : 7), "full", c);
	} else {
		const struct icon *is = r > 30 ? &i_card : s == OWN ? &s_player : &s_card;
		g_icon(is, x - is->w / 2, y - is->h / 2, on ? c : p->fs || r > 30 ? T->accent : T->dim);
	}
}

static PART(DISKS) void scene_first(void)
{
	HERE(DISKS);
	ui_status(!picking ? "Files" : picking == 1 + JOB_COPY ? "Copy to" : "Move to", T->dim);
	ui_light(3, 21 + store * 60, 122, 57);
	for (int s = 0; s < STORES; s++) {
		int y = 21 + s * 60, on = s == store, wrong = about(s);
		uint16_t c = on ? T->sel_text : T->text, pale = on ? c : T->dim;
		if (!g_hit(y, 57))
			continue;
		if (wrong < 2)
			gauge(101, y + 21, 18, 4, s, on, on ? g_mix(T->sel, c, 3) : T->line);
		g_text(&f_bold, 11, y + 3, title(s), c);
		char full[12];
		const char *more = kind;
		if (s == CARD && card_name[0] && !wrong) {
			more = card_name;
		} else if (wrong < 2 && counted(&place[s])) { /* what kind it is means nothing to most people */
			percent(full, place[s].shown);
			more = place[s].shown < FULL ? append(full, " full") : "Full";
		}
		int cut = ui_text(&f_body, 11, y + 20, wrong < 2 ? 71 : 109, more, pale, on);
		if (on)
			wide = cut;
		g_text(&f_body, 11, y + 38, line, wrong != 1 ? pale : on ? c : T->rec);
	}
	if (!picking) {
		footer("");
	} else if (place[OWN].fs && !writable(OWN)) {
		ui_center(142, &f_body, "Settings, Storage", T->dim);
	} else { /* what goes there, not where to: so with the sign of copying or moving */
		int w = g_width(&f_body, file_name), x = w < LCD_W - 24 ? (LCD_W - 16 - w) / 2 : 4;
		if (picking == 1 + JOB_COPY)
			own_icon(SIGN_COPY, x, 144, T->dim, T->bg2);
		else
			g_icon(&s_order, x, 144, T->dim);
		ui_text(&f_body, x + 16, 142, LCD_W - 24, file_name, T->dim, 0);
	}
}

/* a storage and what can be done with it */
enum { R_OPEN, R_CHECK, R_FORMAT };
static int store_row(int i) { return i + (rows == 2); } /* without files only the last two */

static PART(DISKS) void scene_store(void)
{
	HERE(DISKS);
	static const char *const text[] CONST(DISKS) = { "Open", "Check card", "Format card" };
	static const struct icon *const icon[] CONST(DISKS) = { &s_folder, &s_find, &s_bolt };
	struct place *p = &place[store];
	int wrong = about(store), y = store == OWN ? 47 : 43;
	int locked = store == CARD && !writable(CARD);
	const char *more = store == CARD ? card_name : "";
	ui_status(title(store), T->dim);
	if (rows) /* its shine falls behind the words above it */
		ui_mark(place_y(sel) - glide);
	if (!p->in) {
		gauge(63, 57, 33, 7, store, 0, T->line);
		lines(&f_body, 6, LCD_W - 6, lines(&f_bold, 6, LCD_W - 6, 99, 1, kind, T->text), 2, "Insert a card to see its files.", T->text);
	} else if (!p->fs) {
		char s[48];
		strcpy(s, "Format it to use its ");
		append(append(s, kind), " here.");
		tell(18, place_y(0), &i_card, line, store == OWN ? "A computer may help: Settings, Storage, Copy files" : sd_sectors ? s : "It does not answer. Try it in a computer.");
	} else {
		gauge(30, y, 23, 6, store, 0, T->line);
		y -= *more ? 26 : 18;
		ui_text(&f_bold, 60, y, LCD_W - 66, whole, T->text, 0);
		ui_text(&f_body, 60, y + 18, LCD_W - 66, kind, T->dim, 0);
		ui_text(&f_body, 60, y + 34, LCD_W - 66, more, T->dim, 0);
		lines(wrong || locked ? &f_body : &f_bold, 6, LCD_W - 6, store == OWN ? 78 : 70, 1, wrong ? line : locked ? "Can't be changed" : left, wrong ? T->rec : T->text);
		if (store == OWN)
			lines(&f_body, 4, LCD_W - 4, 100, 2, "Add files: Settings, Storage, Copy files", T->dim);
	}
	for (int i = 0; i < rows; i++)
		row(place_y(i), icon[store_row(i)], 0, text[store_row(i)], i == sel);
}

/* ---------- the menu of a file or folder ---------- */

enum { M_OPEN, M_COPY, M_MOVE, M_DELETE, M_DETAILS };
static uint8_t choice[5];

static PART(FOLDER) void menu(void)
{
	HERE(FOLDER);
	cur = sel;
	rows = 0;
	if (opens(ent(cur)))
		choice[rows++] = M_OPEN;
	if (writable(CARD) || writable(OWN))
		choice[rows++] = M_COPY;
	if (writable(store)) {
		choice[rows++] = M_MOVE;
		choice[rows++] = M_DELETE;
	}
	choice[rows++] = M_DETAILS;
	page = MENU;
	sel = 0;
	redraw();
}

static PART(FOLDER) void scene_menu(void)
{
	HERE(FOLDER);
	static const char *const text[] CONST(FOLDER) = { "Open", "Copy to...", "Move to...", "Delete", "Details" };
	static const struct icon *const icon[] CONST(FOLDER) = { &s_play, 0, &s_order, &s_bin, &s_info };
	const char *e = ent(cur);
	char s[12] = "";
	if (e[KIND] & A_FILE)
		amount(s, size_of(e));
	ui_status(e[KIND] & A_FILE ? "File" : "Folder", T->dim);
	ui_mark(place_y(sel) - glide);
	tell(20, place_y(0), sign_of(!(e[KIND] & A_FILE), e + NAME), e + NAME, rows > 4 ? "" : rows > 3 ? s : store ? only_computer : "The card is locked");
	for (int i = 0; i < rows; i++)
		row(place_y(i), icon[choice[i]], SIGN_COPY, text[choice[i]], i == sel);
}

static void scene(void)
{
	static void (*const draw[])(void) = { scene_first, scene_store, scene_folder, scene_menu };
	g_grad(T->bg, T->bg2);
	if (part_in == part_of_page() + 1)
		draw[page]();
	else
		ENDS();
}

/* ---------- going from one to the other ---------- */

static void to_store(void)
{
	page = STORE;
	sel = 0;
	rows = store == OWN ? place[OWN].fs != 0 : place[CARD].fs ? 3 : place[CARD].in ? 2 : 0;
}

static void show_store(void)
{
	to_store();
	redraw();
}

/* the row chosen is to be seen, with one more on either side if there is one */
static void follow(void)
{
	if (sel < top + 1)
		top = sel ? sel - 1 : 0;
	if (sel > top + 3)
		top = sel - 3;
	if (top > rows - 5)
		top = rows - 5;
	if (top < 0)
		top = 0;
}

static void show_rows(void)
{
	page = LIST;
	if (need(FOLDER))
		read_folder();
	follow();
	redraw();
}

static void show_folder(void)
{
	top = 0;
	show_rows();
}

static void show_first(void)
{
	page = FIRST;
	direct = 0;
	redraw();
}

/* From choosing where to, back to what it was about */
static void no_picking(void)
{
	picking = 0;
	strcpy(path, file_dir);
	store = (uint8_t)store_of(path);
	wanted(from_kind, file_name);
	show_folder();
}

/* to the folder above; 0 = it is the first one */
static int above(void)
{
	char *p = strrchr(path, '/');
	if (!p[1])
		return 0;
	wanted(0, p + 1);
	p[p == strchr(path, '/')] = 0;
	return 1;
}

static void up(void)
{
	if (above())
		show_folder();
	else
		show_first();
}

/* Into a storage. To copy or move something there: to the folder of the same name, or the next one above it that there is. */
static void enter(void)
{
	DIR d;
	const char *same = file_dir + 2 * store_of(file_dir);
	strcpy(path, store ? "1:" : "");
	append(path, picking && strlen(same) < sizeof(path) - 2 ? same : "/");
	while (picking && f_opendir(&d, path) != FR_OK && above()) {}
	wanted(0, "");
	show_folder();
}

/* Two files or folders whose names differ in nothing but their case: whoever asks for one gets the first. */
static ALSO(FOLDER) int hidden_twin(int i)
{
	for (int j = i - 1; j <= i + 1; j += 2)
		if (j >= 0 && j < n && same_name(ent(j) + NAME, ent(i) + NAME) && place_of(ent(j)) < place_of(ent(i)))
			return 1;
	return 0;
}

/* Plays a playlist, from the first song on that is there. */
static ALSO(FOLDER) void open_list(const char *name)
{
	int n = 0;
	if (strlen(path) + strlen(name) + 2 > sizeof(path)) { /* there is no more room for the list that plays, either */
		app_say("Name too long");
		return;
	}
	path_join(scratch, path, name);
	while (n < 16 && !play_from(scratch, n))
		n++;
	if (n == 16)
		app_say("Songs not found");
}

static PART(FOLDER) void open_entry(int i)
{
	HERE(FOLDER);
	const char *e = ent(i);
	int kind = opens(e) - 1;
	if (hidden_twin(i)) {
		app_say("Two with this name");
	} else if (!(e[KIND] & A_FILE)) {
		if (strlen(path) + strlen(e + NAME) + 2 > sizeof(path)) {
			app_say("Too many folders");
			return;
		}
		path_join(path, path, e + NAME);
		wanted(0, "");
		show_folder();
	} else if (kind == MUSIC) {
		if (song_file.obj.fs && !strcmp(path, play_dir) && !strcmp(e + NAME, play_name))
			app_say("It is playing");
		else if (player_supported(e + NAME))
			play_request(path, e + NAME, 0, 0);
		else
			open_list(e + NAME);
	} else if (kind > 0) {
		strcpy(file_dir, path);
		strcpy(file_name, e + NAME);
		browse = kind;
		app_page = PAGE_FILE;
		app_next = NEXT_APPS(APP_FILES, -1);
		if (kind == VIDEOS) {
			if (!app_alone(APP_VIDEOS))
				app_next = 0;
		} else {
			app_next = NEXT_APPS(APP_PHOTOS + kind - PHOTOS, APP_FILES);
			leave = 1;
		}
	}
}

/* Whoever is next has to know how much room there is. */
static void count_all(void)
{
	for (int s = 0; s < STORES; s++)
		while (place[s].fs && place[s].n.at < place[s].n.end) {
			count(&place[s]);
			wdt_feed();
			player_fill();
		}
}

/* Hands it over to fileask.c, which comes back to this place. */
static void hand_over(int what)
{
	struct job *job = (struct job *)scratch;
	count_all();
	job->place[0] = from;
	job->card = from_card;
	job->folder = !from_kind;
	strcpy(job->to, path);
	app_page = (uint8_t)(PAGE_FILE + what);
	app_next = NEXT_APPS(APP_FILEASK, APP_FILES);
	leave = 1;
}

/* Where to? First to which storage: the other one is proposed, but to move something the same. */
static void where_to(int what)
{
	picking = (uint8_t)(1 + what);
	if ((what == JOB_COPY || !writable(store)) && writable(!store))
		store = !store;
	show_first();
}

/* The recording of the radio writes to the card or the own storage by itself, and has the memory that filejob.c and card.c need. */
static int taping(void)
{
	if (tape_on)
		app_say("Radio is recording");
	return tape_on;
}

static PART(FOLDER) void choose(int what)
{
	HERE(FOLDER);
	const char *e = ent(cur);
	if (what != M_OPEN && what != M_DETAILS && taping())
		return;
	page = LIST;
	rows = n;
	sel = cur;
	strcpy(file_dir, path);
	strcpy(file_name, e + NAME);
	from = place_of(e);
	from_card = sd_id;
	from_kind = e[KIND] & A_FILE;
	if (what == M_OPEN)
		open_entry(sel);
	else if (what == M_COPY || what == M_MOVE)
		where_to(what == M_COPY ? JOB_COPY : JOB_MOVE);
	else
		hand_over(what == M_DELETE ? JOB_DELETE : JOB_DETAILS);
	if (page == LIST && !leave && !picking)
		redraw();
}

/* ---------- keys ---------- */

/* held for a while */
static uint32_t done_t; /* the last key was dealt with, which takes a while where a long folder is read on */
static int fast(int k)
{
	static int key, times;
	times = k == key && clock_ms() - done_t < 160 ? times + 1 : 0;
	key = k;
	return times > 12;
}

static void step(int k)
{
	int d = k == KEY_MENU ? -1 : 1, old = sel, was = top, far = page == LIST && fast(k), total = before + n + after;
	if (rows < 2)
		return;
	sel += far && total > 12 ? 6 * d : d;
	if (page == LIST && (sel < 0 ? before : sel >= rows ? after : 0)) { /* more of a long folder */
		int over = sel < 0 ? sel : sel - rows + 1;
		memcpy(want, ent(sel < 0 ? 0 : n - 1), NAME + 256);
		read_folder();
		sel += over;
		old = -9;
	}
	if (far && (sel < 0 ? old > 0 : sel >= rows && old >= 0 && old < rows - 1)) /* it stops at an end first */
		sel = sel < 0 ? 0 : rows - 1;
	if (sel < 0 || sel >= rows) { /* around */
		int last = sel < 0;
		if (page == LIST && (before || after)) {
			wanted(last ? A_FILE : 0, last ? "\xf4\x8f\xbf\xbf" : ""); /* no letter comes after this one */
			read_folder();
			old = -9;
		}
		sel = last ? rows - 1 : 0;
	}
	ui_scroll = 0;
	still_t = clock_ms();
	items = -1;
	if (page == LIST)
		follow();
	if (top == was && (sel - old == 1 || old - sel == 1)) {
		int sliding = glide != 0, first = sel > old ? old - sliding : sel; /* still sliding: also in the row before */
		glide = (sel - old) * 15;
		app_draw(place_y(first) - GLOW, (2 + sliding) * ROW_H + 2 * GLOW);
	} else {
		glide = 0;
		app_draw(ROW_Y0 - GLOW, LCD_H);
	}
	if (page == LIST)
		app_draw(138, LCD_H - 138);
}

/* Checking or formatting the card is for card.c. */
static PART(DISKS) void to_card(int page_of_it)
{
	HERE(DISKS);
	struct card *c = (struct card *)scratch;
	struct place *p = &place[CARD];
	count_all();
	memset(c, 0, sizeof(*c));
	strcpy(c->name, card_name);
	c->id = sd_id;
	c->all = p->fs ? bytes(p, p->all) : (uint64_t)sd_sectors * 512;
	c->used = p->fs && p->n.used > 2 ? bytes(p, p->n.used) : 0; /* a folder or two of the system itself do not count */
	c->direct = direct;
	about(CARD);
	if (p->fs)
		strcpy(c->kind, kind);
	app_page = (uint8_t)page_of_it;
	app_next = NEXT_APPS(APP_CARD, APP_FILES);
	leave = 1;
}

static void play(void)
{
	int what = page == STORE && rows ? store_row(sel) : R_OPEN;
	switch (page) {
	case FIRST:
	case STORE:
		if (what != R_OPEN) {
			if (!taping())
				to_card(what == R_CHECK ? CARD_CHECK : CARD_FORMAT);
		} else if (picking && !writable(store)) {
			app_say(place[store].fs ? "Can't be changed" : place[store].in ? "Can't be read" : "Insert a card");
		} else if (place[store].fs) {
			enter();
		} else if (page == FIRST) {
			show_store();
		}
		break;
	case LIST:
		if (picking && !sel)
			hand_over(picking - 1);
		else if (n && !picking && !opens(ent(sel)))
			menu();
		else if (n)
			open_entry(sel - (picking != 0));
		break;
	default:
		choose(choice[sel]);
	}
}

static int back(void)
{
	if ((page == FIRST && !picking) || (page == STORE && direct))
		return 0;
	if (page == FIRST) {
		no_picking();
	} else if (page == STORE) {
		show_first();
	} else if (page == LIST) {
		up();
	} else {
		page = LIST;
		rows = n;
		sel = cur;
		redraw();
	}
	return 1;
}

/* A card went in or out; or a song has been deleted that was opened here, and then the next one takes its place. */
static void look_again(void)
{
	int same = place[store].fs && place[store].fs->id == volume;
	if (seen_rev == store_rev || !need(DISKS))
		return;
	seen_rev = store_rev;
	look(CARD);
	look_after();
	if (picking) { /* with what was to be copied, or with the place for it */
		picking = store_of(file_dir) ? picking : 0;
		show_first();
	} else if (page == LIST && same && place[store].fs) {
		if (n)
			memcpy(want, ent(sel), NAME + 256);
		show_rows();
	} else if (page == FIRST || store == OWN) {
		redraw();
	} else if (page == STORE || !place[CARD].fs) {
		show_store();
	} else {
		strcpy(path, "/");
		wanted(0, "");
		show_folder();
	}
}

static int key(int k)
{
	int stays = 1;
	if (app_busy) /* look_after() */
		return 1;
	switch (k) {
	case KEY_MENU:
	case KEY_DOWN:
		if (page == FIRST) {
			store = !store;
			redraw();
		} else {
			step(k);
		}
		break;
	case KEY_NEXT:
		if (page == FIRST && !picking)
			show_store();
		else if (page != LIST || picking)
			play();
		else if (n)
			menu();
		break;
	case KEY_PLAY:
		play();
		break;
	case KEY_BACK:
	case KEY_PREV:
		stays = back();
		break;
	case KEY_AGAIN:
	case KEY_ANEW:
		part_in = 0;
		look_again();
		if (!need(part_of_page()))
			return 0;
		if (fresh) /* it is drawn now anyway */
			complete();
		fresh = 0;
		return 1;
	}
	stays = stays && !leave;
	if (stays)
		draw_fresh();
	done_t = clock_ms();
	return stays;
}

/* ---------- */

static int open(void)
{
	int what = app_page;
	app_page = PAGE_FIRST;
	if (!need(DISKS))
		return 1;
	look(CARD);
	look(OWN);
	if (what != PAGE_MENDED)
		look_after();
	else
		what = PAGE_FIRST;
	seen_rev = store_rev;
	store = (uint8_t)(what >= PAGE_FILE ? store_of(file_dir) : what == PAGE_OWN || (what == PAGE_FIRST && !place[CARD].fs && place[OWN].fs));
	if (what >= PAGE_FILE && place[store].fs) {
		strcpy(path, file_dir);
		page = LIST;
		wanted(what == PAGE_FOLDER ? 0 : A_FILE, file_name);
		if (need(FOLDER)) {
			read_folder();
			complete();
		}
		follow();
	} else if (what != PAGE_FIRST) {
		direct = what < PAGE_CARD_HERE;
		to_store();
	}
	return 1;
}

/* What is in the folder chosen, some at a time, or what the file chosen is */
static PART(FOLDER) void look_inside(void)
{
	HERE(FOLDER);
	static const char what[][16] CONST(FOLDER) = { "Can't be opened", "Song", "Photo", "Video", "Book" };
	const char *e = sel < (picking != 0) ? 0 : ent(sel - (picking != 0));
	FRESULT r = FR_OK;
	if (items < 0) {
		inside.sect = 0;
		items = inners = 0;
		inner_sign = e ? sign_of(!(e[KIND] & A_FILE), e + NAME) : sign_of(!from_kind, file_name);
		if (!e) { /* what would come here */
			strcpy(inner[0], "+ ");
			strncpy(inner[inners++] + 2, file_name, sizeof(*inner) - 3);
		} else if (e[KIND] & A_FILE) {
			uint16_t d;
			int k = opens(e);
			strcpy(inner[0], k == 1 + MUSIC && !player_supported(e + NAME) ? "Playlist" : what[k]);
			memcpy(&d, e + DATE_AT, 2);
			inners = 1 + (*date_text(inner[1], d) != 0);
		} else {
			path_join((char *)strip, path, e + NAME);
			r = f_opendir(&inside, (char *)strip);
		}
	}
	for (int i = 0; i < 16 && r == FR_OK && inside.sect; i++) {
		r = f_readdir(&inside, &fno);
		if (r == FR_OK && fno.fname[0] && shown(0)) {
			if (inners < 5)
				strncpy(inner[inners++], fno.fname, sizeof(*inner) - 1);
			items++;
		}
		player_fill();
	}
	if (r != FR_OK)
		items = -1;
	if (!inside.sect || r != FR_OK) {
		still_t = clock_ms() + 0x40000000; /* done */
		if (!inners)
			strcpy(inner[inners++], r != FR_OK ? "Can't be read" : "Nothing in here");
	}
}

static void tick(void)
{
	static uint32_t t, glide_t;
	uint32_t now = clock_ms();
	if (app_busy == APP_OVER)
		return;
	look_again();
	for (int s = 0; s < STORES; s++) {
		struct place *p = &place[s];
		int was = p->bad, counts = p->n.at < p->n.end;
		if (counts)
			count(p);
		p->bad |= s == CARD && sd_errors != p->errors;
		if (p->bad != was || (counts && p->n.at == p->n.end)) /* on an empty card the ring stays as it is, and a folder may show what is free */
			redraw();
	}
	draw_fresh();
	if (app_busy == APP_OVER)
		return;
	if (glide && now - glide_t >= 10) {
		glide_t = now;
		glide /= 2;
		app_draw(place_y(sel - 1), 3 * ROW_H);
	}
	if (now - t < 45)
		return;
	t = now;
	if (wide)
		app_draw(page == FIRST ? 41 + store * 60 : place_y(sel), 21);
	if (page == FIRST || page == STORE) { /* the rings fill */
		for (int s = 0; s < STORES; s++) {
			struct place *p = &place[s];
			int d = share(p) - p->shown;
			if (!d || (page == STORE && s != store))
				continue;
			p->shown += d / 4 ? d / 4 : d;
			if (page == FIRST)
				app_draw(21 + s * 60, 57);
			else
				app_draw(20, 51); /* of either storage */
		}
	}
	if (page == LIST && rows && (int32_t)(now - still_t) > (rows > 4 ? 250 : 0)) {
		int was = items < 0 ? -1 : inners;
		look_inside();
		int y = rows > 4 || inners == was ? 138 : place_y(rows);
		app_draw(y, LCD_H - y);
	}
}

/* For an alarm: afterwards it goes on at the same place. */
static void close(void)
{
	if (!ringing)
		return;
	app_next = 0; /* perhaps a storage was to be put in order: that is seen again when Files comes back, if it is still there */
	if (page < LIST && !picking)
		return;
	if (!picking) {
		const char *e = ent(page == MENU ? cur : sel);
		strcpy(file_dir, path);
		strcpy(file_name, n ? e + NAME : "");
		from_kind = n ? e[KIND] & A_FILE : 0;
	}
	app_page = from_kind ? PAGE_FILE : PAGE_FOLDER;
}

APP_HEAD app_files = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 0 };
