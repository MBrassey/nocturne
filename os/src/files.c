/* Files: both storages, what is in them, and the choice of what to do with it. See files.h.
 *
 * The program is larger than its place in memory. Two parts of it take turns there, behind what is always needed: one for the pages of the
 * storages, one for those of folders. They do not know each other: the linker makes sure. */
#include "files.h"
#include "bits.h"
#include "fileui.h"
#include "names.h"
#include "filecount.h"
#include "keys.h"
#include "player.h"
#include "codec.h"
#include "diskio.h"
#include "sd.h"
#include "nand.h"
#include "newfile.h"
#include "tapes.h"
#include "alarm.h"
#include "load.h"
#include "style.h"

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
static const struct count nobody_knows = { .at = 1 }; /* how many are in use: that could not be read. So they are not counted, nor are any left to count */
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
	} else if (!p->n.end) { /* FatFs has just tried that, and could not */
		p->n = nobody_knows;
		p->bad = 1;
	}
}

/* Counts on for a moment, if the file system does not know itself how much of it is in use. */
static void count(struct place *p)
{
	if (!count_on(p->fs, &p->n)) {
		p->bad = 1;
		p->n = nobody_knows;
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
static BRIEF char kind[TR_ROOM], line[TR_ROOM], whole[32], left[TR_ROOM];
enum { LINE_W = 111 }; /* the room for `line` on the first page */
static ALSO(DISKS) int about(int s)
{
	static const char system[][6] CONST(DISKS) = { "", "FAT12", "FAT16", "FAT32", "exFAT" };
	struct place *p = &place[s];
	char b[TR_ROOM];
	if (!p->in) {
		strcpy(kind, tr("No card"));
		strcpy(line, tr("Put one in"));
		return 0;
	}
	if (!p->fs) {
		amount(kind, (uint64_t)(s ? nand_sectors : sd_sectors) * 512);
		strcpy(line, tr("Can't be read"));
		return 1;
	}
	if (picking && !writable(s)) {
		int shut = s == OWN && or_closed(0);
		strcpy(kind, tr(shut ? "Can't be changed" : s ? "Only a computer" : sd_locked ? "It is locked and" : "It is damaged and"));
		strcpy(line, shut ? "" : tr(s ? "can copy to it" : "can't be changed"));
		return 2;
	}
	strcpy(kind, system[p->fs->fs_type]);
	amount(whole, bytes(p, p->all));
	amount(b, bytes(p, p->all - p->n.used));
	tr_put(left, "_ free", b);
	strcpy(line, left);
	char *unit = strchr(b, ' '), *same = strchr(whole, ' ');
	if (unit && same && !strcmp(unit, same)) { /* 1.4 of 32 GB, but 820 MB */
		*unit = 0;
		tr_put(line, "_ of _ free", b);
		tr_put(line, line, whole);
		if (g_width(&f_body, line) > LINE_W) /* 119 of 119 GB, in longer words than the English ones */
			strcpy(line, left);
	}
	if (p->n.at < p->n.end)
		strcpy(line, strcpy(left, tr("Counting")));
	if (p->bad || (!writable(s) && s == CARD)) { /* there is nothing wrong with a player that only reads its own */
		strcpy(line, tr(p->bad ? "Parts can't be read" : "Can't be changed"));
		return 1;
	}
	return 0;
}

/* ---------- what is in a folder ---------- */

static uint32_t from, from_card; /* place of what is to be copied or moved, and sd_id then; its kind */
static int from_kind;
static int items;               /* in the folder chosen: how many so far, or -1 */
static DIR inside;              /* it, while they are counted */
static char inner[5][40];       /* below a short list: the first names in there, or what the file chosen is and from when */
static int inners;
static const struct icon *inner_sign;
#include "filelist.h"

/* ---------- drawing ---------- */

/* Why nothing can be changed here. A computer cannot change such a card, either. */
static const char *stays(void) { return store == OWN ? or_closed("Only a computer can change it: Settings, Storage, Copy files") : no_place(); }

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
	uint16_t back = on > 0 ? T->sel : g_mix(T->bg, T->bg2, y / 10), t = on > 0 ? T->sel_text : T->text;
	uint16_t c = on > 0 ? T->sel_text : icon == &s_bin ? T->rec : T->accent;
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
	static const struct icon *const known[2 + KINDS] CONST(FOLDER) = { 0, 0, &s_photo, &s_video, &s_book, 0 };
	const char *e = ent(i);
	if (e[KIND] & NEW) {
		row(y, 0, SIGN_NEW, "New folder", on);
		return;
	}
	int k = opens(e);
	const struct icon *icon = !(e[KIND] & A_FILE) ? &s_folder : k == 1 + MUSIC && !player_supported(e + NAME) ? &s_list : known[k];
	row(y, icon, k && k <= KINDS ? SIGN_SONG : SIGN_PAGE, e + NAME, on ? 1 : -(e[KIND] & HIDDEN));
}

/* the line at the bottom, with the key that shows more */
static void footer(const char *left)
{
	FIT_BOTH(&f_body, left, "Menu", LCD_W - 27);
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

/* Which storage it is, and how much is free there: the other one may have a folder of the same name. */
static ALSO(FOLDER) void foot_of_storage(void)
{
	const struct place *p = &place[store];
	char s[2 * TR_ROOM], b[TR_ROOM];
	int to_come = (int)(p->n.end - p->n.at); /* below 0: nobody_knows */
	strcpy(s, tr(title(store)));
	if (to_come >= 0)
		append(s, ": ");
	if (to_come > 0) {
		append(s, tr("Counting"));
	} else if (!to_come) {
		amount(b, bytes(p, p->all - p->n.used));
		tr_put(s + strlen(s), "_ free", b);
		if (g_width(&f_body, s) > LCD_W - 8) /* in longer words than the English ones */
			tr_put(s, "_ free", b);
	}
	ui_center(142, &f_body, s, T->dim);
}

/* How large the file chosen is, or how much is in the folder chosen */
static ALSO(FOLDER) void foot_of_entry(const char *e)
{
	char s[TR_ROOM] = "";
	if (e[KIND] & A_FILE)
		amount(s, size_of(e));
	else if (items > 9999)
		num_str(s, (uint32_t)items);
	else if (items > 0)
		tr_num(s, "_ inside", (uint32_t)items);
	footer(items || e[KIND] & A_FILE ? s : "Empty");
}

static PART(FOLDER) void scene_folder(void)
{
	HERE(FOLDER);
	const char *name = strrchr(path, '/') + 1;
	int adds = !picking && n && ent(n - 1)[KIND] & NEW;
	ui_names(*name ? name : title(store), T->dim);
	if (n == adds && !picking)
		tell(18 + adds * ROW_H, 136, &i_folder, damaged ? "Can't be read" : "Empty",
		     damaged ? store == OWN ? "Keep a copy of your files" : "Check the card. Copy what you can" :
		     writable(store) ? "" : stays());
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
	if (picking || !n || (adds && sel == n - 1))
		foot_of_storage();
	else
		foot_of_entry(ent(sel));
}

enum { FULL = 4076 }; /* 99.5 percent */
static ALSO(DISKS) int counted(const struct place *p) { return p->fs && p->n.at == p->n.end; }

static ALSO(DISKS) void gauge(int x, int y, int r, int w, int s, int on, uint16_t none)
{
	struct place *p = &place[s];
	uint16_t c = on ? ON_GLASS : T->text;
	int full = p->shown > 3890 && !on;
	char t[8];
	ring(x, y, r, w, p->shown, none, full ? T->rec : on ? c : T->accent, full ? T->rec : on ? c : T->glow);
	if (r > 20 && counted(p)) { /* what is free stands beside it, so a number alone could be that */
		int word = g_width(&f_body, "full"), both = word <= 26; /* of a longer one the ring would hide the ends */
		percent(t, p->shown);
		if (p->shown < FULL || !both)
			g_text(&f_body, x - g_width(&f_body, t) / 2, y - (both ? 13 : 7), t, c);
		if (both)
			g_text(&f_body, x - word / 2, y - (p->shown < FULL ? 1 : 7), "full", c);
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
		uint16_t c = on ? ON_GLASS : T->text, pale = on ? c : T->dim;
		if (!g_hit(y, 57))
			continue;
		if (wrong < 2)
			gauge(101, y + 21, 16, 4, s, on, on && GLASS > 99 ? g_mix(T->sel, c, 3) : T->line);
		if (!*line) /* two lines are in the middle */
			y += 9;
		const char *more = kind;
		if (place[s].fs && wrong < 2) /* the ring says how full it is, and what kind it is means nothing to most people */
			more = s == CARD && !wrong && card_name[0] ? card_name : counted(&place[s]) && place[s].shown >= FULL ? "Full" : "";
		g_text(&f_bold, 11, y + (*more ? 3 : 13), title(s), c); /* alone it stands beside the middle of the ring */
		int cut = ui_text(&f_body, 11, y + 20, wrong < 2 ? 71 : 109, more, pale, on);
		if (on)
			wide = cut;
		FIT(&f_body, line, LINE_W);
		g_text(&f_body, 11, y + 38, line, wrong != 1 ? pale : on ? c : T->rec);
	}
	if (!picking) {
		footer("");
	} else if (place[OWN].fs && !writable(OWN)) {
		ui_center(142, &f_body, or_closed("Settings, Storage"), T->dim);
	} else { /* what goes there, not where to: so with the sign of copying or moving */
		int w = g_width(&f_body, file_name), x = w < LCD_W - 24 ? (LCD_W - 16 - w) / 2 : 4;
		if (picking == 1 + JOB_COPY)
			own_icon(SIGN_COPY, x, 144, T->dim, T->bg2);
		else
			g_icon(&s_order, x, 144, T->dim);
		ui_text(&f_body, x + 16, 142, LCD_W - 24, file_name, T->dim, 0);
	}
}

/* They get fuller up to what there is */
static PART(DISKS) void fill_rings(void)
{
	HERE(DISKS);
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
		lines(&f_body, lines(&f_bold, 99, 1, kind, T->text), 2, "Insert a card to see its files", T->text);
	} else if (!p->fs) {
		char s[2 * TR_ROOM];
		tr_put(s, "Format it to use its _ here", kind);
		tell(18, place_y(0), &i_card, line,
		     store == OWN ? "A computer may help: Settings, Storage, Copy files" : sd_sectors ? s : "It does not answer. Try it in a computer");
	} else {
		gauge(30, y, 23, 6, store, 0, T->line);
		y -= *more ? 26 : 18;
		ui_text(&f_bold, 60, y, LCD_W - 66, whole, T->text, 0);
		ui_text(&f_body, 60, y + 18, LCD_W - 66, kind, T->dim, 0);
		ui_text(&f_body, 60, y + 34, LCD_W - 66, more, T->dim, 0);
		lines(wrong || locked ? &f_body : &f_bold, store == OWN ? 78 : 70, 1, wrong ? line : locked ? "Can't be changed" : left, wrong ? T->rec : T->text);
		if (store == OWN)
			lines(&f_body, 100, 2, or_closed("Add files: Settings, Storage, Copy files"), T->dim);
	}
	for (int i = 0; i < rows; i++)
		row(place_y(i), icon[store_row(i)], 0, text[store_row(i)], i == sel);
}

/* ---------- the menu of a file or folder ---------- */

enum { M_OPEN, M_COPY, M_MOVE, M_NAME, M_DELETE, M_DETAILS, M_FOLDER };
static uint8_t choice[6];
static uint8_t fixed_here; /* Move and New name are pale, and only say why */

/* What the player itself looks for under this name and in this place, on both storages: there it stays. It can be copied, and deleted. The menu has all rows all
 * the same: where somebody expects Move, there must not be Delete. What nobody else can make any use of is not on show (OWN_FILES). */
static const char fixed[] = "/Music\0/Photos\0/Videos\0/Books\0/REC\0/Style\0/Radio.txt\0/Music/Favorites.m3u8\0/Style/theme.txt\0/Style/wallpaper.bmp\0"
	"/Style/wallpaper before.bmp\0/Style/boot.bmp\0";
static __attribute__((noinline)) int is_fixed(const char *name) /* in the common part: that of the menu is full */
{
	const char *p = fixed, *is = (const char *)strip;
	path_join((char *)strip, path, name);
	while (*p && !same_name(p, is + 2 * store))
		p += strlen(p) + 1;
	return *p;
}

static void choose(int what);
static PART(FOLDER) void menu(void)
{
	HERE(FOLDER);
	cur = sel;
	if (ent(cur)[KIND] & NEW) { /* there is nothing to choose from */
		choose(M_FOLDER);
		return;
	}
	int i = 0;
	if (opens(ent(cur)))
		choice[i++] = M_OPEN;
	if (writable(CARD) || writable(OWN))
		choice[i++] = M_COPY;
	if (writable(store)) {
		fixed_here = (uint8_t)is_fixed(ent(cur) + NAME);
		choice[i++] = M_MOVE;
		choice[i++] = M_NAME;
		choice[i++] = M_DELETE;
	}
	choice[i++] = M_DETAILS;
	rows = i;
	page = MENU;
	sel = 0;
	redraw();
}

static PART(FOLDER) int refused(int what) { return fixed_here && (what == M_MOVE || what == M_NAME); }

static PART(FOLDER) void scene_menu(void)
{
	HERE(FOLDER);
	static const char *const text[] CONST(FOLDER) = { "Open", "Copy to...", "Move to...", "New name", "Delete", "Details" };
	static const struct icon *const icon[] CONST(FOLDER) = { &s_play, 0, &s_order, &s_tag, &s_bin, &s_info };
	const char *e = ent(cur);
	char s[TR_ROOM] = "";
	if (e[KIND] & A_FILE)
		amount(s, size_of(e));
	if (rows == ROWS) /* they take the whole screen */
		ui_names(e + NAME, T->dim);
	else
		ui_status(e[KIND] & A_FILE ? "File" : "Folder", T->dim);
	ui_mark(place_y(sel) - glide);
	if (rows < ROWS)
		tell(20, place_y(0), sign_of(!(e[KIND] & A_FILE), e + NAME), e + NAME, rows > 4 ? "" : writable(store) ? s : stays());
	for (int i = 0; i < rows; i++)
		row(place_y(i), icon[choice[i]], SIGN_COPY, text[choice[i]], i == sel ? 1 : -refused(choice[i]));
}

static void scene(void)
{
	static void (*const draw[])(void) = { scene_first, scene_store, scene_folder, scene_menu };
	g_grad(T->bg, T->bg2);
	style_waves();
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
static PART(DISKS) void enter(void)
{
	HERE(DISKS);
	DIR d;
	const char *same = file_dir + 2 * store_of(file_dir);
	strcpy(path, store ? "1:" : "");
	append(path, picking && strlen(same) < sizeof(path) - 2 ? same : "/");
	while (picking && f_opendir(&d, path) != FR_OK && above()) {}
	wanted(0, "");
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

/* A photo, film, book or new version: the program for it is next, and then this one again. */
static ALSO(FOLDER) void open_with(int kind, const char *name)
{
	strcpy(file_dir, path);
	strcpy(file_name, name);
	if (kind < KINDS)
		browse = kind;
	app_page = PAGE_FILE;
	app_next = NEXT_APPS(APP_FILES, -1);
	if (kind == VIDEOS) {
		if (!app_alone(APP_VIDEOS))
			app_next = 0;
	} else {
		app_next = NEXT_APPS(kind < KINDS ? APP_PHOTOS + kind - PHOTOS : APP_UPDATE, APP_FILES);
		leave = 1;
	}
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
		open_with(kind, e + NAME);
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
	job->what = (uint8_t)what;
	card_news |= new_waits; /* is it still there afterwards? */
	app_page = (uint8_t)(PAGE_FILE + what);
	app_next = NEXT_APPS(what < JOB_NAME ? APP_FILEASK : APP_NAME, APP_FILES);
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
	if (refused(what)) {
		app_say("The player needs it");
		return;
	}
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
		hand_over(what == M_NAME ? JOB_NAME : what == M_FOLDER ? JOB_FOLDER : what == M_DELETE ? JOB_DELETE : JOB_DETAILS);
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

/* Another row is chosen now: the light glides there if it is the one beside. old, was: the row before, or -9 if that one is not here any more, and the
 * first one in sight then */
static void show_step(int old, int was)
{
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
			wanted(last ? A_FILE : 0, last ? last_name : "");
			read_folder();
			old = -9;
		}
		sel = last ? rows - 1 : 0;
	}
	show_step(old, was);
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
	c->known = p->n.at == p->n.end;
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
			app_say(!place[store].fs ? place[store].in ? "Can't be read" : "Insert a card" : store ? or_closed("Can't be changed") : "Can't be changed");
		} else if (place[store].fs) {
			enter();
			show_folder();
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

/* What can be said at once: what the file is and from when it is, or, without e, what would come here. A folder is opened. */
static ALSO(FOLDER) FRESULT look_first(const char *e)
{
	static const char what[][16] CONST(FOLDER) = { "Can't be opened", "Song", "Photo", "Video", "Book", "New version" };
	inside.sect = 0;
	items = inners = 0;
	inner_sign = e ? sign_of(!(e[KIND] & A_FILE), e + NAME) : sign_of(!from_kind, file_name);
	if (!e) {
		strcpy(inner[0], "+ ");
		strncpy(inner[inners++] + 2, file_name, sizeof(*inner) - 3);
	} else if (e[KIND] & A_FILE) {
		uint16_t d;
		int k = opens(e);
		strcpy(inner[0], tr(k == 1 + MUSIC && !player_supported(e + NAME) ? "Playlist" : what[k]));
		memcpy(&d, e + DATE_AT, 2);
		inners = 1 + (*date_text(inner[1], d) != 0);
	} else {
		path_join((char *)strip, path, e + NAME);
		return f_opendir(&inside, (char *)strip);
	}
	return FR_OK;
}

/* What is in the folder chosen, some at a time, or what the file chosen is */
static PART(FOLDER) void look_inside(void)
{
	HERE(FOLDER);
	const char *e = sel < (picking != 0) ? 0 : ent(sel - (picking != 0));
	FRESULT r = FR_OK;
	if (e && e[KIND] & NEW) {
		still_t = clock_ms() + 0x40000000;
		items = inners = 0;
		return;
	}
	if (items < 0)
		r = look_first(e);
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
			strcpy(inner[inners++], tr(r != FR_OK ? "Can't be read" : "Nothing in here"));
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
		if (p->bad != was || (counts && p->n.at >= p->n.end)) /* on an empty card the ring stays as it is, and a folder may show what is free */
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
		app_draw(page == FIRST ? 41 + store * 60 : place_y(sel), page == FIRST ? 30 : 21);
	if (page < LIST)
		fill_rings();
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
