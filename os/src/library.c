/* See library.h. Folders are read again whenever they are needed: any number of songs works, and looking around
 * does not disturb the song that plays. */
#include <stddef.h>
#include <string.h>
#include "library.h"
#include "settings.h"
#include "nand.h"
#include "gfx.h"
#include "lists.h"
#include "app.h"
#include "diskio.h"
#include "sd.h"
#include "player.h"
#include "shuffle.h"
#include "hw.h"
#include "lcd.h"

int stores;
uint32_t store_rev, folder_rev, folder_seen;
FATFS store_fs[STORES];

char cwd[256], play_dir[256], play_name[256], scratch[300];
int loose, grid, nent, ntiles, win_at, win_all, np_idx, np_total;
FILINFO fno;
static DIR dir;
static char name_a[258], name_b[258]; /* while a folder is being read */

/* ---------- names ---------- */

int upper(int c) { return c >= 'a' && c <= 'z' ? c - 32 : c & 0xff; }
static int digit(int c) { return c >= '0' && c <= '9'; }
int hex_digit(int c)
{
	c = upper(c);
	return digit(c) ? c - '0' : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1;
}

/* Without regard to capital letters and accents, numbers in numeric order (2 before 10); 0 only for the same name. */
int name_cmp(const char *x, const char *y)
{
	const char *x0 = x, *y0 = y;
	for (;;) {
		if (digit(*x) && digit(*y)) {
			int m = 0, n = 0;
			while (*x == '0')
				x++;
			while (*y == '0')
				y++;
			while (digit(x[m]))
				m++;
			while (digit(y[n]))
				n++;
			if (m != n)
				return m - n;
			for (; m && *x == *y; m--, x++, y++)
				;
		}
		uint32_t c = g_plain(g_next(&x));
		int d = (int)(c - g_plain(g_next(&y)));
		if (d)
			return d;
		if (!c)
			return strcmp(x0, y0);
	}
}

/* The order of the Library: capitals without accents, one blank between words, no "The" before it. In front of a number stands
 * how many digits it has, so that 9 comes before 10. One byte for a letter, so that the first few say most of the name. */
void name_key(uint8_t *key, const char *s)
{
	const char *p = s;
	uint8_t *to = key, *number = 0;
	int gap = 0;
	memset(key, 0, NAME_KEY);
	for (uint32_t c; to < key + NAME_KEY - 5 && (c = g_plain(g_next(&p)));) {
		if (c == '\'' || c == 0x2019 || c - 0x300 < 0x70)
			continue;
		if (c - 0x7f < 14) /* g_plain() has numbers of its own for AE, O with a stroke, OE and so on */
			c = (uint8_t)"AOOLDTD"[(c - 0x7f) >> 1];
		if (c == 0xdf)
			c = 'S';
		int digit = c - '0' < 10, far = c >= 0xc0 && c - 0x2000 >= 0x1040 && c < 0xfd00;
		if (!digit)
			number = 0;
		if (!digit && !far && c - 'A' >= 26) {
			gap = to > key;
			continue;
		}
		if (number) {
			++*number;
		} else {
			if (c == '0' && *p >= '0' && *p <= '9')
				continue;
			if (gap)
				*to++ = ' ';
			gap = 0;
			if (digit) {
				number = to++;
				*number = '"';
			}
		}
		if (c - 0x390 < 160) { /* Greek and Cyrillic */
			c -= 0x390 - 0x5b;
		} else if (far) {
			*to++ = 0xff;
			*to++ = (uint8_t)(c >> 8);
		}
		*to++ = (uint8_t)c;
	}
	if (!memcmp(key, "THE ", 4) && key[4])
		memmove(key, key + 4, NAME_KEY - 4);
	if (!*key)
		strncpy((char *)key, s, NAME_KEY - 1);
}

/* What follows in b after a; 0 = it does not begin with that. */
static const char *tail_of(const char *a, const char *b)
{
	for (; *a; a++, b++)
		if (upper(*a) != upper(*b))
			return 0;
	return b;
}

int same_name(const char *a, const char *b)
{
	b = tail_of(a, b);
	return b && !*b;
}

void path_join(char *out, const char *d, const char *name)
{
	size_t n = strlen(d);
	memcpy(out, d, n);
	if (n && out[n - 1] != '/')
		out[n++] = '/';
	strcpy(out + n, name + (n && *name == '/'));
}

/* its last part: what it is called in its folder */
char *path_name(char *path)
{
	char *p = strrchr(path, '/');
	return p ? p + 1 : path;
}
/* takes that off */
void path_up(char *path)
{
	char *p = path + strlen(path);
	while (p > path && *p != '/')
		p--;
	p[p == path || p[-1] == ':'] = 0;
}

/* behind the number in front of a name: "03 - ", or "003 ", but "500 Miles" has none */
static const char *past_number(const char *s)
{
	const char *e = s;
	while (digit(*e) && e < s + 9)
		e++;
	if (e == s || *e != ' ')
		return s;
	if (e[1] == '-' && e[2] == ' ')
		return e + 3;
	return e == s + 3 && *s == '0' ? e + 1 : s;
}

/* a name without its extension */
static void bare_name(char *out, int cap, const char *s)
{
	int n = 0, dot = 0;
	for (; s[n]; n++)
		if (s[n] == '.')
			dot = n;
	if (dot)
		n = dot;
	if (n > cap - 1) /* never cut a character in half */
		for (n = cap - 1; n && (s[n] & 0xc0) == 0x80; n--)
			;
	memcpy(out, s, (size_t)n);
	out[n] = 0;
}

/* for display: no leading "001 - ", no extension, "Memo 7" for a recording */
void pretty_name(char *out, int cap, const char *s)
{
	if ((!memcmp(s, "MEMO", 4) || !memcmp(s, "LECT", 4)) && digit(s[4]) && digit(s[7]) && s[8] == '.') {
		for (s += 4; *s == '0'; s++)
			;
		strcpy(out, "Memo ");
		out += 5;
		cap -= 5;
	}
	bare_name(out, cap, past_number(s));
}

uint32_t name_sum(const char *s, int bits)
{
	uint32_t h = sum_until(s, strlen(s));
	return bits < 32 ? (h ^ h >> bits) & ((1u << bits) - 1) : h;
}

uint32_t song_sum(const char *d, const char *name)
{
	return (name_sum(d, 32) * 31 + name_sum(name, 32)) * 2654435769u;
}

/* ---------- the storages ---------- */

int store_of(const char *path) { return path[0] == '1' && path[1] == ':' ? OWN : CARD; }

const char *own_file(const char *name)
{
	static char path[40] = "1:";
	strncpy(path + 2, name, sizeof(path) - 3);
	return can_write(OWN) ? path : HAS(CARD) ? path + 2 : 0;
}

int among(const char *these, const char *name)
{
	while (*these && !tail_of(these, name))
		these += strlen(these) + 1;
	return *these;
}

int is_own(const char *name) { return among("A02OS.\0" "A02BOOKS.\0" "LIBRARY.IDX\0" ".queue.m3u8\0", name); }

FRESULT store_mount(int s)
{
	disk_forget(s);
	FRESULT r = f_mount(&store_fs[s], s ? "1:" : "", 1);
	stores = (stores & ~(1 << s)) | (r == FR_OK) << s;
	store_look(s);
	store_rev++;
	app_works |= 2; /* the Library has to look again */
	player_fill();
	return r;
}

/* A card that no longer answers has been pulled out: say so instead of showing an empty folder. */
static int dir_open(const char *path)
{
	FRESULT r = f_opendir(&dir, path);
	if (r == FR_DISK_ERR) /* the next call starts the card anew */
		r = f_opendir(&dir, path);
	if (r == FR_DISK_ERR || r == FR_NOT_READY || r == FR_INVALID_OBJECT || r == FR_NOT_ENABLED || r == FR_NO_FILESYSTEM)
		stores &= ~(1 << store_of(path));
	return r == FR_OK;
}

int browse;
char file_dir[256], file_name[256];
uint32_t file_failed;

/* Beside a kind. ONLY: these files, but no folders and no playlists. BESIDE: songs elsewhere than in the folder for music: no films. */
#define ONLY KINDS
#define BESIDE (2 * KINDS)
int music_in(const char *dir)
{
	const char *in = tail_of("/Music", dir + 2 * store_of(dir));
	return !in || (*in && *in != '/') ? MUSIC | BESIDE : MUSIC;
}

/* is it one of this kind, by its ending? The pictures of an album are not photos, and the player's own lists are not books. */
int is_kind(int kind, const char *name)
{
	static const char *const ends[KINDS + 1] = { "M3U M3U8 PLS ", "JPG JPEG JFIF BMP GIF ", "AMV AVI MP4 M4V MOV MKV WEBM WMV MPG 3GP ", "TXT ", "" };
	const char *dot = strrchr(name, '.');
	if (kind % KINDS == MUSIC && player_supported(name))
		return !(kind & BESIDE) || !is_kind(VIDEOS, name);
	if (!dot || among("RADIO.TXT\0" "THEME.TXT\0", name) || (kind == PHOTOS && among("COVER.\0" "FOLDER.\0", name)))
		return 0;
	for (const char *e = ends[kind % BESIDE]; *e; e++) {
		const char *p = dot + 1;
		for (; *p && upper(*p) == *e; p++, e++)
			;
		if (!*p && *e == ' ')
			return 1;
		while (*e != ' ')
			e++;
	}
	return 0;
}

static uint8_t passed; /* files of other kinds in folders. At the top the system has some of its own */
int belongs(const DIR *d, int kind)
{
	/* At the top of a storage: the folders of the programs, and those that phones and cameras make. In front of each a number with
	 * a bit for every kind that is looked for in it. */
	static const char known[] = "1Music\0" "2Photos\0" "4Videos\0" "8Books\0" "0Style\0" "6DCIM\0" "6Pictures\0" "6Movies\0"
		"0Android\0" "0LOST.DIR\0";
	int folder = fno.fattrib & AM_DIR;
	if (fno.fname[0] == '.' || (fno.fattrib & (AM_HID | AM_SYS)) || (folder && kind & ONLY))
		return 0;
	if (!folder) {
		int is = is_kind(kind, fno.fname);
		if (!is && d->obj.sclust)
			passed = 1;
		return is;
	}
	for (const char *k = known; *k && !d->obj.sclust; k += strlen(k) + 1)
		if (same_name(fno.fname, k + 1))
			return *k >> kind % KINDS & 1;
	return 1;
}

int next_entry(DIR *d, int kind)
{
	while (f_readdir(d, &fno) == FR_OK && fno.fname[0]) {
		wdt_feed();
		player_fill();
		if (belongs(d, kind))
			return 1;
	}
	return 0;
}

/* ---------- the folder on show ---------- */

/* Where the files may lie: what is in these folders is the top. Songs belong into Music, but whoever copies a
 * folder beside it finds it too. Recordings are only in theirs. */
#define IN_ROOT(s) ((s) & 1)
#define MEMOS KINDS
static const char *const place[KINDS + 1] = { "1:/Music", "1:/Photos", "1:/Videos", "1:/Books", "1:" REC_DIR };
#define PLACE(kind) (place[kind] + 3)

const char *source(int kind, int s) { return (IN_ROOT(s) ? "1:/" : place[kind]) + (s < 2) * 2; }

static int source_of(int kind, const char *d)
{
	int s = SOURCES - 1;
	while (s >= 0 && (!same_name(d, source(kind, s)) || (kind == MEMOS && IN_ROOT(s))))
		s--;
	return s;
}

int is_rec(const char *dir) { return source_of(MEMOS, dir) >= 0; }
const char *rec_dir(void) { return can_write(CARD) ? source(MEMOS, 0) : can_write(OWN) ? source(MEMOS, 2) : 0; }
const char *no_place(void) { return !HAS(CARD) ? "Insert an SD card" : sd_locked ? "Card is locked" : "Can't write to card"; }
const char *no_save(const char *path) { return path && can_write(store_of(path)) ? "Can't save: is it full?" : no_place(); }

/* Names are packed in a pool, with a sorted index. Before each stands its kind and, at the top, its source. A
 * folder with more names than fit is shown in windows; moving past either end reads the next one. */
#define MAXENT 512
#define POOL 7200
#define KEY 2
static LISTS char pool[POOL] __attribute__((aligned(4)));
static LISTS uint16_t ent[MAXENT];
static char key[258];
static uint32_t used;
static uint8_t shared; /* so many bytes, behind a number, are the same in the names of all songs here: their rows leave them out */
static enum { NOTHING, NUMBER, DOTS } front; /* and have this in front instead */

int ent_kind(int i) { return pool[ent[i]]; }
int ent_number(int i) { return win_at + pool[ent[i] + 1] - '0'; }
static char *raw_name(int i) { return &pool[ent[i] + KEY]; }

const char *ent_name(int i)
{
	if (ent_kind(i) != K_LIST)
		return raw_name(i);
	pretty_name(name_a, sizeof(name_a), raw_name(i));
	return name_a;
}

void row_name(char *out, int cap, const char *name)
{
	const char *own = past_number(name);
	int n = (int)(own - name);
	own += shared;
	if (!front) {
		pretty_name(out, cap, own);
		return;
	}
	if (front == DOTS) {
		name = "...";
		n = 3;
	}
	memcpy(out, name, (size_t)n);
	bare_name(out + n, cap - n, own);
}

/* The songs of a folder often have the artist in front, all the same one: up to a dash the rows leave out what all names share. If two in a
 * row would look the same then, all keep their numbers: "01 - The title", "02 - The title". Without numbers they begin with the last word
 * that all share. A number does not stand alone: the parts of an audio book have a word before it. */
static void find_shared(void)
{
	enum { CLEAR = 96, LETTERS = 16 }; /* so many pixels of a name are in a row before its end fades; that is about so many letters */
	for (int rest = 0; rest < 2; rest++) { /* first of whole names, then of what the rows would show */
		const char *a = 0;
		int n = 255, at;
		for (int i = 0; i < nent; i++) {
			if (ent_kind(i) != K_SONG)
				continue;
			const char *b = past_number(raw_name(i)) + shared;
			if (rest)
				b = past_number(b);
			if (a) {
				int k = 0;
				while (a[k] && a[k] == b[k])
					k++;
				if (rest && (k >= LETTERS || a[k] == b[k]) && b != raw_name(i) + shared)
					front = NUMBER;
				if (k < n)
					n = k;
			}
			a = b;
		}
		if (n == 255 || front) /* one alone keeps its name */
			return;
		for (at = n; at; at--) { /* where a word begins */
			const char *e = a + at;
			if (e[-1] != ' ' || *e == '-' || (!rest && e[-2] != '-'))
				continue;
			while (digit(*e))
				e++;
			if (*e != '.')
				break;
		}
		if (rest) {
			if (!at || n < LETTERS || g_width(&f_body, a) - g_width(&f_body, a + n) <= CLEAR)
				return;
			front = DOTS;
		}
		shared = (uint8_t)(shared + at);
	}
}

int at_top(void) { return !*cwd && !loose; }

/* What is shown as one folder: at the top all places of the kind, for the recordings both of theirs; -1 = cwd alone */
static int together(void) { return !*cwd ? browse : strcmp(cwd, REC_DIR) ? -1 : MEMOS; }
const char *ent_dir(int i) { return together() < 0 ? cwd : source(together(), pool[ent[i] + 1] - '0'); }

static int key_cmp(const char *a, const char *b)
{
	int d = *a != *b ? *a - *b : name_cmp(a + KEY, b + KEY);
	return d ? d : a[1] - b[1];
}

static void key_set(char *k, int kind, int s, const char *name)
{
	k[0] = (char)kind;
	k[1] = (char)('0' + s);
	strcpy(k + KEY, name);
}

static void ent_drop(int i)
{
	uint32_t at = ent[i], n = strlen(&pool[at]) + 1;
	memmove(&pool[at], &pool[at + n], used - at - n);
	used -= n;
	nent--;
	for (int j = 0; j < nent; j++) {
		if (j >= i)
			ent[j] = ent[j + 1];
		if (ent[j] > at)
			ent[j] = (uint16_t)(ent[j] - n);
	}
}

/* Files name_a in its place; when space runs out the names furthest from the start of the window (its end when
 * reading backwards) make room. */
static void ent_add(int back)
{
	char *e = name_a, *limit = name_b; /* limit: nothing from here on fits any more */
	uint32_t n = strlen(e) + 1;
	if (!nent)
		limit[0] = 0;
	if (limit[0] && (key_cmp(e, limit) < 0) == back)
		return;
	while (nent == MAXENT - 4 || used + n > POOL - 40) { /* room for what window() adds */
		int far = back ? 0 : nent - 1;
		if ((key_cmp(e, &pool[ent[far]]) < 0) == back) {
			strcpy(limit, e);
			return;
		}
		strcpy(limit, &pool[ent[far]]);
		ent_drop(far);
	}
	memcpy(&pool[used], e, n);
	int lo = 0, hi = nent++;
	while (lo < hi) {
		int m = (lo + hi) / 2;
		if (key_cmp(e, &pool[ent[m]]) < 0)
			hi = m;
		else
			lo = m + 1;
	}
	memmove(&ent[lo + 1], &ent[lo], (size_t)(nent - 1 - lo) * sizeof(ent[0]));
	ent[lo] = (uint16_t)used;
	used += n;
}

static void ent_tile(int kind, int s, const char *name)
{
	key_set(&pool[used], kind, s, name);
	ent[nent++] = (uint16_t)used;
	used += strlen(name) + KEY + 1;
}

static int looks; /* into such folders */

void *lists_drop(void)
{
	grid = nent = ntiles = win_at = win_all = 0;
	used = shared = front = 0;
	return pool;
}
_Static_assert(POOL >= LISTS_ROOM, "too little memory to lend");

void *lists_spare(uint32_t bytes) { return used + bytes <= POOL ? pool + POOL - bytes : 0; }

/* 1 = there is a file of the kind on show in the folder `scratch`, one from the root, or in one inside it. It looks only so deep. */
static int files_in(int deep)
{
	DIR d;
	size_t n = strlen(scratch);
	int found = ++looks > 32; /* each takes longer the more there are */
	if (found || f_opendir(&d, scratch) != FR_OK)
		return found;
	while (!found && next_entry(&d, browse | BESIDE)) {
		found = !(fno.fattrib & AM_DIR) || !deep || n + strlen(fno.fname) + 2 > sizeof(scratch);
		if (!found) {
			path_join(scratch, scratch, fno.fname);
			found = files_in(deep - 1);
			scratch[n] = 0;
		}
	}
	f_closedir(&d);
	return found;
}

/* A folder or list is about to be read. Whether the songs of playlists are there is looked up for a second, then they get the benefit
 * of the doubt. */
static uint32_t begun;
static void begin(void)
{
	folder_rev++;
	folder_seen = store_rev;
	begun = clock_ms();
}
static int late(void) { return clock_ms() - begun > 1000; }

/* Is any of the first songs of the playlist `scratch` there? */
static int list_worth(void)
{
	int found = late();
	if (!found && list_open(scratch))
		for (int n = 0; !found && list_next(); n++)
			found = n == 16 || late() || list_find();
	return found;
}

/* Folders in the root that are not shown beside the others: what is in them has a place of its own. */
static int apart(const char *name)
{
	const char *const own[] = { PLACE(MUSIC), PLACE(browse), PLACE(MEMOS) };
	int i = 3;
	while (i && !same_name(name, own[i - 1]))
		i--;
	return i;
}

/* The playlist cwd is shown in pages, without the songs that are not there: PAGE entries from number `at` on, or, if none of them
 * is left, the next ones in direction d. In place of its source each has its number on the page. */
#define PAGE 27
_Static_assert(PAGE * (KEY + 256) <= POOL, "a page");
static void list_page(int at, int d)
{
	int tries = 0;
	begin();
	do {
		at = at < 0 ? (win_all - 1) / PAGE * PAGE : at < win_all ? at : 0;
		lists_drop();
		if (list_open(cwd))
			for (win_at = at; list_next(); win_all++) {
				int n = win_all - at;
				if (n < 0 || n >= PAGE || (!late() && !list_find()))
					continue;
				ent_tile(K_SONG, n, list_name());
			}
		at += d * PAGE;
	} while (!nent && ++tries * PAGE < win_all);
}

/* ..the page with entry n: the row */
static int list_at(int n)
{
	int i = 0;
	win_all = n + 1;
	list_page(n / PAGE * PAGE, 1);
	while (i < nent - 1 && ent_number(i) < n)
		i++;
	return i;
}

uint8_t other_files;

/* Reads the folder: the entries from `from` on (0 = the first), or with back those before it (0 = the last). Photos are not listed one by one:
 * their program shows them, so in every folder they are one tile beside the others, as songs are at the top. */
static void window(const char *from, int back)
{
	int songs, before, again = 0, first = browse == PHOTOS || at_top(), all = together();
once_more:
	songs = before = looks = passed = 0;
	begin();
	lists_drop();
	for (int s = 0; s < (all < 0 ? 1 : SOURCES); s += all == MEMOS ? 2 : 1) {
		const char *d = all < 0 ? cwd : source(all, s);
		if (!HAS(store_of(d)) || !dir_open(d))
			continue;
		while (next_entry(&dir, browse ? browse : music_in(d))) {
			int kind = fno.fattrib & AM_DIR ? K_DIR : browse || player_supported(fno.fname) ? K_SONG : K_LIST;
			songs += kind == K_SONG;
			if (kind == K_SONG ? first : loose)
				continue;
			key_set(name_a, kind, s, fno.fname);
			if (kind != K_SONG && strlen(d) + strlen(fno.fname) + 2 <= sizeof(scratch)) { /* one with a longer path is only shown */
				path_join(scratch, d, fno.fname);
				if (kind == K_LIST ? !list_worth() : first && IN_ROOT(s) && (apart(fno.fname) || !files_in(2)))
					continue;
			}
			win_all++;
			if (from) {
				int c = key_cmp(name_a, from);
				before += c < 0;
				if ((c < 0) != back)
					continue;
			}
			ent_add(back);
		}
		if (f_closedir(&dir) != FR_OK && !again++)
			goto once_more; /* the card failed: that was not the whole folder */
	}
	other_files = passed; /* the music goes on, and passes by others */
	win_at = !back ? before : (from ? before : win_all) - nent;
	find_shared();
	int end = first && win_at + nent == win_all;
	if (end) {
		static const char *const all[KINDS] = { "All songs", "All photos", "All videos", "All books" };
		if (songs)
			ent_tile(K_LOOSE, 0, nent ? "Others" : all[browse]);
		for (int s = 0, any = 0; s < SOURCES && !browse && !any; s += 2) {
			const char *d = source(MEMOS, s);
			if (!HAS(store_of(d)) || !dir_open(d))
				continue;
			any = next_entry(&dir, ONLY);
			f_closedir(&dir);
			if (any)
				ent_tile(K_REC, 0, "Memos");
		}
	}
	grid = !nent || (songs && !first) ? 0 : win_all > MOST_TILES ? AS_LIST : AS_TILES;
	ntiles = nent;
	if (end && !browse && nent && songs + win_all) {
		static const char find[] = "Find music";
		if (grid == AS_TILES && nent > 2 && nent & 1)
			ent_tile(K_GAP, 0, find);
		ent_tile(K_FIND, 0, find);
	}
}

/* Reads cwd and returns the row of an entry, wherever in the folder it is; kind 0: the first. */
static int read_at(int kind, int s, const char *name)
{
	key_set(key, kind, s < 0 ? 0 : s, name);
	for (int again = 0; again < 2; again++) {
		window(again ? key : 0, kind > K_LIST); /* these are at the end */
		for (int i = 0; kind && i < nent; i++)
			if (ent_kind(i) == kind && (kind > K_LIST || !key_cmp(&pool[ent[i]], key)))
				return i;
		if (!kind || kind > K_LIST || nent >= win_all)
			break;
	}
	if (!nent && win_all) /* it is gone, and nothing comes after it */
		window(0, 0);
	return 0;
}

const char *folder_name(void)
{
	const char *last = path_name(cwd);
	if (loose == LISTED) {
		pretty_name(name_a, sizeof(name_a), last);
		return name_a;
	}
	return loose && !browse ? "Songs" : !*cwd ? PLACE(browse) : !strcmp(cwd, REC_DIR) ? "Memos" : last;
}

int folder_read(void)
{
	if (loose == LISTED)
		return list_at(strcmp(cwd, play_list) ? 0 : np_idx);
	const char *d = browse ? file_dir : play_dir, *name = browse ? file_name : play_name;
	int all = together(), s = all < 0 ? -!same_name(cwd, d) : source_of(all, d); /* -1 = it is not here */
	return read_at(s < 0 || !*name ? 0 : browse == PHOTOS || at_top() ? K_LOOSE : K_SONG, s, name);
}

int folder_top(void)
{
	const char *d = browse ? file_dir : *play_list ? play_list : play_dir;
	loose = *cwd = 0;
	if (source_of(browse, d) >= 0)
		return read_at(K_LOOSE, 0, "");
	if (!browse && is_rec(d))
		return read_at(K_REC, 0, "");
	for (int s = 0; s < SOURCES; s++) {
		size_t n = strlen(source(browse, s)) - IN_ROOT(s);
		if (memcmp(d, source(browse, s), n) || d[n] != '/' || !d[n + 1])
			continue;
		strcpy(name_a, d + n + 1);
		char *end = strchr(name_a, '/');
		if (end)
			*end = 0;
		return read_at(end || d != play_list ? K_DIR : K_LIST, s, name_a);
	}
	return read_at(0, 0, "");
}

int folder_find(void)
{
	loose = *cwd = 0;
	return read_at(K_FIND, 0, "");
}

int folder_up(void)
{
	int tile = !*cwd ? K_LOOSE : !strcmp(cwd, REC_DIR) ? K_REC : 0, kind = loose ? K_LIST : K_DIR;
	loose = 0;
	if (tile) {
		*cwd = 0;
		return read_at(tile, 0, "");
	}
	strcpy(name_a, path_name(cwd));
	path_up(cwd);
	int s = source_of(browse, cwd), of_memos = source_of(MEMOS, cwd);
	if (s >= 0)
		*cwd = 0;
	if (of_memos >= 0)
		strcpy(cwd, REC_DIR);
	return read_at(kind, of_memos >= 0 ? of_memos : s, name_a);
}

int folder_enter(int i)
{
	int kind = ent_kind(i);
	if (kind == K_LOOSE) {
		if (browse == PHOTOS)
			return -2;
		loose = 1;
	} else if (kind == K_REC) {
		strcpy(cwd, REC_DIR);
	} else {
		if (strlen(ent_dir(i)) + strlen(raw_name(i)) + 2 > sizeof(cwd))
			return -1;
		path_join(scratch, ent_dir(i), raw_name(i));
		strcpy(cwd, scratch);
		loose = kind == K_LIST ? LISTED : 0;
	}
	return folder_read();
}

int folder_of_song(void)
{
	browse = MUSIC;
	loose = source_of(MUSIC, play_dir) >= 0;
	strcpy(cwd, loose ? "" : is_rec(play_dir) ? REC_DIR : play_dir);
	return folder_read();
}

int folder_step(int d)
{
	int last = nent - 1;
	if (loose == LISTED) {
		list_page(win_at + d * PAGE, d);
		return d < 0 ? nent - (nent > 0) : 0;
	}
	while (last > 0 && ent_kind(last) > K_LIST)
		last--;
	if (win_all <= last + 1 || !nent)
		return -1;
	int around = d > 0 ? win_at + last + 1 >= win_all : !win_at;
	if (!around)
		strcpy(key, &pool[ent[d > 0 ? last : 0]]);
	window(around ? 0 : key, d < 0);
	return d < 0 ? nent - (nent > 0) : !around && nent > 1; /* forwards it starts with the row we came from */
}

/* ---------- the songs around the one that plays ---------- */

static struct round round_now;

void pick_afresh(void) { round_now.n = 0; }

static uint32_t rnd(void)
{
	static uint32_t x;
	x = x ? x : cycles() | 1;
	x ^= x << 13;
	x ^= x >> 17;
	return x ^= x << 5;
}

/* The songs to choose from are those of the folder; for one that lies beside the folders they are all of "Songs",
 * wherever they lie, and for a recording all of "Memos": all = MUSIC or MEMOS then, else -1. next_song() goes through them:
 * src = where it is; open = what counts there, 0 = no folder is open; bad = the card failed on the way. With `folders` set they are
 * not songs, but the folders there. */
static int src, open, bad, folders;
static int all_of(void)
{
	return source_of(MUSIC, play_dir) >= 0 ? MUSIC : is_rec(play_dir) ? MEMOS : -1;
}
static uint32_t listed; /* the length of the playlist when its songs were counted */

static int next_song(int all)
{
	for (;;) {
		while (open && next_entry(&dir, folders ? MUSIC : open))
			if (!folders || (fno.fattrib & AM_DIR && !(IN_ROOT(src) && apart(fno.fname))))
				return 1;
		if (open)
			bad |= f_closedir(&dir) != FR_OK;
		src += all == MEMOS && src >= 0 ? 2 : 1;
		if (src >= (all < 0 ? 1 : SOURCES))
			return 0;
		const char *d = all < 0 ? play_dir : source(all, src);
		open = (store_of(d) == CARD || HAS(OWN)) && dir_open(d) ? ONLY | music_in(d) : 0;
	}
}

static void first_song(void)
{
	src = -1;
	open = bad = 0;
}

/* Which number comes after number cur, or with step -1 before it. -1 = that was all */
static int shuffled(int cur, int step, int wrap)
{
	return (int)round_step(&round_now, rnd(), (uint32_t)np_total, (uint32_t)cur, step, wrap);
}

/* The shuffled order counts the songs as they come: go through them again up to the chosen one. */
static int pick_shuffled(int all, int want)
{
	int n, again = 0;
	do {
		n = 0;
		first_song();
		while (want >= 0 && next_song(all))
			if (n++ == want) {
				strcpy(play_name, fno.fname);
				if (all >= 0)
					strcpy(play_dir, source(all, src));
				f_closedir(&dir);
				return 1;
			}
	} while (bad && !again++);
	return 0;
}

void song_take(void)
{
	strcpy(play_dir, WORK->path);
	strcpy(play_name, list_name());
}

/* The same for a playlist, which is open. Songs that are not there are skipped. */
static int pick_listed(int how, int step, int wrap)
{
	uint32_t t0 = clock_ms(), t;
	int cur = np_idx, tries = np_total;
	do {
		t = clock_ms() - t0;
		cur = how >= PICK_SHUFFLE && t < 4000 ? shuffled(cur, step, wrap) : cur + step;
		if (cur < 0 && step < 0)
			cur = np_total - 1;
		if (cur == np_total && wrap)
			cur = 0;
		if ((unsigned)cur >= (unsigned)np_total || !tries-- || t > 15000)
			return 0;
	} while (!list_take(cur));
	song_take();
	np_idx = cur;
	return how;
}
/* How long it is, and where in it the song that plays: near the place that it had. */
static void place_listed(void)
{
	int near = -1, cur = np_idx;
	for (np_total = 0; list_next(); np_total++)
		if (list_plays() && (near < 0 || np_total - cur < cur - near))
			near = np_total;
	np_idx = near >= 0 ? near : cur <= np_total ? cur - 1 : -1; /* it is not in it any more: what followed has moved up */
}

/* Does the name just read come before the best one so far ("" = none), or in direction -1 after it? Then it takes its place. */
static int nearer(char *best, int d)
{
	if (*best && name_cmp(fno.fname, best) * d >= (d < 0)) /* of equal ones in several places the first, or backwards the last */
		return 0;
	strcpy(best, fno.fname);
	return 1;
}

int pick(int how, int wrap)
{
	char *best = name_a, *edge = name_b;
	int cur, again = 0, of_best = 0, of_edge = 0, step = how & 1 ? 1 : -1;
	int all = all_of(), from = all < 0 ? 0 : source_of(all, play_dir);
	uint32_t size = *play_list ? list_open(play_list) : 0;
	if (size) {
		if (how == PICK_NONE || size != listed) /* it has changed */
			place_listed();
		listed = size;
		if (np_total)
			return how ? pick_listed(how, step, wrap) : 0;
	}
	do { /* once more when the card failed: that was not the whole folder */
		*best = *edge = np_idx = np_total = 0;
		cur = -1; /* it may be gone */
		first_song();
		while (next_song(all)) {
			int d = name_cmp(fno.fname, play_name);
			if (!d) /* the same name in two places */
				d = src - from;
			np_total++;
			np_idx += d < 0;
			if (!d)
				cur = np_total - 1;
			if (how == PICK_NEXT || how == PICK_PREV) {
				if (d * step > 0 && nearer(best, step))
					of_best = src;
				if (nearer(edge, step))
					of_edge = src;
			}
		}
	} while (bad && !again++);
	if (np_total) /* the playlist is gone, or empty: on in the folder of its song. Or the card is out, and may come back */
		*play_list = 0;
	if (how >= PICK_SHUFFLE) /* without a song to go on from, any one begins a new round */
		return pick_shuffled(all, cur < 0 && np_total ? (int)(rnd() % (uint32_t)np_total) : shuffled(cur, step, wrap));
	if (!*best && wrap) {
		best = edge;
		of_best = of_edge;
	}
	if (!*best)
		return 0;
	strcpy(play_name, best);
	if (all >= 0)
		strcpy(play_dir, source(all, of_best));
	np_idx = (np_idx + (step < 0 ? np_total - 1 : cur >= 0)) % np_total; /* the one behind a song that is gone has its number now */
	return 1;
}

/* When all songs of a folder were played, the next folder follows: first those in it, then those beside it, as they are shown. Backwards it
 * is the same way. Where somebody keeps the things of a phone there may be hundreds without a song: after two seconds in one of the
 * folders at the top it is on beside that. `song`: the path of the one that was the last. */
int folder_on(int how, char *song)
{
	int on = how & 1, in = on, late;
	uint32_t t0 = clock_ms(), t = t0;
	if (*play_list || !HAS(store_of(play_dir))) /* its card is out, and may come back */
		return 0;
	*play_name = 0;
	for (;;) {
		late = clock_ms() - t > 2048;
		if (!in || late) /* there is no other in here: on beside it */
			do {
				char *name = path_name(play_dir);
				if (name == play_dir || all_of() >= 0 || clock_ms() - t0 > 8192)
					goto none;
				strcpy(play_name, name);
				path_up(play_dir);
			} while (late && all_of() < 0);
		folders = 1;
		in = pick(on ? PICK_NEXT : PICK_PREV, !*play_name);
		folders = 0;
		if (all_of() >= 0)
			t = clock_ms();
		if (in && strlen(play_dir) + strlen(play_name) + 2 > sizeof(play_dir))
			continue;
		if (in)
			path_join(play_dir, play_dir, play_name);
		*play_name = 0;
		if (in == on && pick(how, 1)) {
			pick_afresh();
			return 1;
		}
	}
none:
	strcpy(play_name, path_name(song));
	path_up(song);
	strcpy(play_dir, song);
	return 0;
}

int file_step(int d)
{
	char *best = name_a, *edge = name_b;
	*best = *edge = 0;
	if (!dir_open(file_dir))
		return 0;
	while (next_entry(&dir, browse)) {
		int c = name_cmp(fno.fname, file_name) * d;
		if ((fno.fattrib & AM_DIR) || !c)
			continue;
		if (c > 0)
			nearer(best, d);
		nearer(edge, d);
	}
	f_closedir(&dir);
	if (*edge)
		strcpy(file_name, *best ? best : edge);
	return *edge != 0;
}

/* Goes through the folders of both storages, what is inside one before what follows it. */
#define DEPTH 5
struct waiting waiting;
int song_find(uint32_t sum, uint32_t mask, uint32_t ms)
{
	static DIR walk[DEPTH];
	char *path = WORK->path;
	uint32_t t0 = clock_ms();
	int found = 0;
	for (int s = SOURCES + 1; s > 0 && !found; s -= 2) { /* where the last song was, then all there is */
		int n = 0;
		strcpy(path, s > SOURCES ? play_dir : source(MUSIC, s));
		if (!*path || !HAS(store_of(path)) || f_opendir(&walk[0], path) != FR_OK) /* at the start there was no song yet */
			continue;
		while (n >= 0 && !found && clock_ms() - t0 < ms) {
			if (!next_entry(&walk[n], music_in(path))) {
				f_closedir(&walk[n--]);
				path_up(path);
			} else if (!(fno.fattrib & AM_DIR)) {
				found = !((song_sum(path, fno.fname) ^ sum) & mask);
			} else if (n + 1 < DEPTH && strlen(path) + strlen(fno.fname) + 2 < sizeof(play_dir)) {
				path_join(path, path, fno.fname);
				if (f_opendir(&walk[n + 1], path) == FR_OK)
					n++;
				else
					path_up(path);
			}
		}
		for (; n >= 0; n--)
			f_closedir(&walk[n]);
	}
	strcpy(WORK->line, fno.fname);
	return found;
}
