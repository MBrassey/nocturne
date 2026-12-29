/* Shell: Home / Music / Bluetooth / Now playing / Recorder / Style / Settings.
 * M = up, VOL = down, Next / Prev = right / left, Play = open, Back = back, hold Back = power.
 * Music keeps playing while other screens are used: the player calls back into the interface.
 * Every screen is one scene function drawn through gfx.c. */
#include <stddef.h>
#include <string.h>
#include "ui.h"
#include "viz.h"
#include "keys.h"
#include "audio.h"
#include "player.h"
#include "guard.h"
#include "power.h"
#include "powermenu.h"
#include "recapp.h"
#include "bt.h"
#include "crash.h"
#include "shuffle.h"
#include "sd.h"
#include "ff.h"
#include "util.h"

#ifdef SIM
#define RESULT
#else
#define RESULT __attribute__((section(".bss.result"), aligned(4)))
#endif

enum { S_HOME, S_MUSIC, S_BT, S_DEV, S_REC, S_STYLE, S_SETTINGS, S_OUT, S_SONG, S_ASK };
enum { H_MUSIC, H_BT, H_NOW, H_REC, H_STYLE, H_SETTINGS, H_POWER, NHOME };
#define NSCROFF 4
#define VOLMAX 30
#define HICODE __attribute__((noinline, section(".hicode"))) /* there is no room for more beside the rest (link.ld) */

void disk_forget(int pass);
int disk_card(void);
#include "nand.h"

FATFS card_fs;
static int mounted;
static char cwd[256] = "/";
static int nent, sel, top, screen = S_HOME, home_sel, dev;
static int vol = 12, wired_vol = 12, backlight = 7, shuffle, repeat, scr_off = 2, bt_auto;
static int playing;  /* a track is loaded (it may be paused) */
static int np_open;  /* ..and its screen is showing */
static int live;     /* the player holds an open song.. */
static int np_paused; /* ..which is paused */
static int dark;     /* screen switched off by the timer */
static int soak;     /* endurance test, started over USB */

static int sounding(void) { return live && !np_paused; }

#ifdef SIM
void sim_settled(void (*redraw)(void), int player); /* sim.c: what is on show must be what a full redraw gives */
void sim_must(int ok, const char *what);
#endif
static void draw_screen(void);
static void show_toast(const char *s);
static void ui_key(int k);
static int land(int kind, const char *name);

/* Live state at a fixed address (0x102000): the computer can read it over USB while the player runs,
 * and write .cmd to press keys or reboot. See tools/player.py. */
struct tele {
	uint32_t magic, beat, cmd, ladder, gpio1, pmukey, screen, sel, nent, last_key, keys, mount, sectors;
	uint32_t sd_retries, sd_errors, underruns, timeouts, have_vol, battery, usb, ms;
	uint32_t raw[2], poke_addr, poke_val, bt_state, bt_ndev, bt_cur, bt_abs, bt[8], playing, secs, crash[14], step, pictures;
};
volatile struct tele tele RESULT;

static void tele_update(void)
{
	tele.magic = 0x4e4f4354;
	tele.beat++;
	tele.ladder = REG(0xc0010064) & 0x3ff;
	tele.gpio1 = REG(0xc01c0234);
	tele.pmukey = REG(0xc001002c);
	tele.screen = (uint32_t)(np_open ? 100 : screen);
	tele.sel = (uint32_t)sel;
	tele.nent = (uint32_t)nent;
	tele.sectors = sd_sectors;
	tele.sd_retries = sd_retries;
	tele.sd_errors = sd_errors;
	tele.underruns = audio_underruns;
	tele.timeouts = audio_timeouts;
	tele.have_vol = (uint32_t)keys_have_vol;
	tele.battery = battery_raw();
	tele.usb = (uint32_t)usb_powered();
	tele.ms = clock_ms();
	tele.bt_state = (uint32_t)bt_state;
	tele.bt_ndev = (uint32_t)bt_ndev;
	tele.bt_cur = (uint32_t)bt_cur;
	tele.bt_abs = (uint32_t)bt_abs;
	for (int i = 0; i < 8; i++)
		tele.bt[i] = bt_stat[i];
	tele.playing = (uint32_t)playing;
	tele.secs = player_secs;
	uint32_t c = tele.cmd;
	if (c) {
		tele.cmd = 0;
		if (c == 0xadf0)
			power_reboot_adfu();
		else if (c == 0x5706)
			power_reboot_stock();
		else if (c == 0x50a0 || c == 0x50a1)
			REC->soak = (uint32_t)(soak = c & 1);
		else if (c == 0xb7)
			bt_raw(tele.raw[0], tele.raw[1]);
		else if (c <= KEY_VOLDN)
			key_inject = c;
	}
}

/* ---------- volume: headphones with their own control get it, otherwise the DAC ---------- */

static int fade = 20; /* 20 = full; lower while the sleep timer runs out */

static void apply_volume(void)
{
	int dac = vol ? 0x40 + vol * (0xff - 0x40) / VOLMAX : 0;
	if (bt_state == BT_CONNECTED && bt_abs) {
		dac = 0xbe;
		bt_set_volume(vol * 127 / VOLMAX);
	}
	audio_volume((uint32_t)(fade < 20 && dac ? 0x40 + (dac - 0x40) * fade / 20 : dac));
}

/* ---------- saved settings: /A02OS.CFG on the card ---------- */

#define CFG_PATH "/A02OS.CFG"
#define CFG_MAGIC 0x41303243u /* "C20A" */
#define CFG_VER 4
struct cfg {
	uint32_t magic;
	uint8_t version, theme, vol, backlight, jack_guard, order, scr_off, bt_auto, bt_last[6], turn, chime_off;
	uint32_t pos, secs; /* where the last track stopped */
	char dir[256], name[256];
	uint32_t sum;
};
static struct cfg cfg_saved, cfg_now;
static int chime_off;
static char np_name[64];
static void pretty_name(char *out, int cap, const char *name);

static char play_dir[256], play_name[256];
static uint32_t play_pos, play_secs;

static uint32_t cfg_sum(const struct cfg *c)
{
	const uint8_t *p = (const uint8_t *)c;
	uint32_t h = 2166136261u; /* FNV-1a over everything before .sum */
	for (unsigned i = 0; i < offsetof(struct cfg, sum); i++)
		h = (h ^ p[i]) * 16777619u;
	return h;
}

static void cfg_current(struct cfg *c)
{
	memset(c, 0, sizeof(*c));
	c->magic = CFG_MAGIC;
	c->version = CFG_VER;
	c->theme = (uint8_t)theme_idx;
	c->vol = (uint8_t)wired_vol;
	c->backlight = (uint8_t)backlight;
	c->jack_guard = (uint8_t)jack_guard;
	c->order = order_pack(shuffle, repeat);
	c->scr_off = (uint8_t)scr_off;
	c->bt_auto = (uint8_t)bt_auto;
	memcpy(c->bt_last, bt_last, 6);
	c->pos = play_pos;
	c->secs = play_secs;
	strcpy(c->dir, play_dir);
	strcpy(c->name, play_name);
	c->turn = cfg_saved.turn;
	c->chime_off = (uint8_t)chime_off;
	c->sum = cfg_sum(c);
}

/* The file holds two copies, written in turn: losing power while writing one leaves the other.
 * After the settings comes the health record of this run and of the one before (crash.h). */
#define CFG_SLOT 1024u
static struct { struct cfg cfg; struct record run, before; } slot_now;
_Static_assert(sizeof(slot_now) <= CFG_SLOT, "settings slot size");

static int cfg_read(FIL *f, struct cfg *c, uint32_t slot)
{
	UINT br;
	return f_lseek(f, slot * CFG_SLOT) == FR_OK && f_read(f, c, sizeof(*c), &br) == FR_OK && br == sizeof(*c) &&
		c->magic == CFG_MAGIC && c->version == CFG_VER && c->sum == cfg_sum(c);
}

/* Read once, from the first card seen: later the player's own state is the newer one. Missing, short
 * or corrupt file: keep the defaults. Values are range-checked. */
static void settings_load(void)
{
	static int done;
	FIL f;
	struct cfg *c = &cfg_now;
	if (done || f_open(&f, CFG_PATH, FA_READ) != FR_OK)
		return;
	done = 1;
	int a = cfg_read(&f, &cfg_now, 0), b = cfg_read(&f, &cfg_saved, 1);
	int newer = b && (!a || (int8_t)(cfg_saved.turn - cfg_now.turn) > 0);
	UINT br;
	if (LAST->magic != REC_MAGIC && (a || b) && f_lseek(&f, (uint32_t)newer * CFG_SLOT) == FR_OK
		&& f_read(&f, &slot_now, sizeof(slot_now), &br) == FR_OK && br == sizeof(slot_now) && slot_now.run.magic == REC_MAGIC) {
		*LAST = slot_now.run;
		LAST->from_card = 1;
	}
	f_close(&f);
	if (!a && !b) {
		cfg_saved.magic = 0;
		return;
	}
	if (newer)
		cfg_now = cfg_saved;
	if (c->theme < ui_nthemes())
		ui_set_theme(c->theme);
	if (c->vol <= VOLMAX) {
		wired_vol = c->vol;
		if (bt_state != BT_CONNECTED)
			vol = wired_vol;
	}
	if (c->backlight >= 2 && c->backlight <= 10)
		backlight = c->backlight;
	jack_guard = c->jack_guard != 0;
	if (c->order < NORDERS)
		order_unpack(c->order, &shuffle, &repeat);
	if (c->scr_off < NSCROFF)
		scr_off = c->scr_off;
	bt_auto = c->bt_auto != 0;
	chime_off = c->chime_off != 0;
	memcpy(bt_last, c->bt_last, 6);
	c->dir[255] = c->name[255] = 0;
	if (!playing) {
		strcpy(play_dir, c->dir);
		strcpy(play_name, c->name);
		play_pos = c->pos;
		play_secs = c->secs;
	}
	cfg_saved = *c;
	pretty_name(np_name, sizeof(np_name), play_name);
	apply_volume();
}

/* Writes only when something changed since the last load/save. */
static uint32_t save_t;
static int save_all; /* write in any case: the health record matters */
static void settings_save(void)
{
	FIL f;
	UINT bw;
	if (live) {
		play_pos = player_pos;
		play_secs = player_secs;
	}
	cfg_current(&cfg_now);
	if (!mounted || (!save_all && !memcmp(&cfg_now, &cfg_saved, sizeof(cfg_now))))
		return;
	save_all = 0;
	if (f_open(&f, CFG_PATH, FA_WRITE | FA_OPEN_ALWAYS) != FR_OK)
		return;
	/* A new file begins with the first copy: before the second would lie whatever the card held there,
	 * even the settings of a file deleted earlier. */
	cfg_now.turn = (uint8_t)(cfg_now.turn + 1 + (!f_size(&f) && !(cfg_now.turn & 1)));
	cfg_now.sum = cfg_sum(&cfg_now);
	slot_now.cfg = cfg_now;
	slot_now.run = *REC;
	slot_now.before = *LAST;
	player_fill();
	FRESULT fr = f_lseek(&f, (cfg_now.turn & 1) * CFG_SLOT);
	if (fr == FR_OK)
		fr = f_write(&f, &slot_now, sizeof(slot_now), &bw);
	player_fill();
	if (f_close(&f) == FR_OK && fr == FR_OK && bw == sizeof(slot_now))
		cfg_saved = cfg_now;
}

/* Switching off or leaving on purpose: the saved record says so. */
void last_save(int how)
{
	REC->how = (uint32_t)how;
	save_all = 1;
	settings_save();
}

/* ---------- names and folders ---------- */

static int up(int c) { return c >= 'a' && c <= 'z' ? c - 32 : c & 0xff; }
static int digit(int c) { return c >= '0' && c <= '9'; }

/* case-insensitive, numbers in numeric order (2 before 10); 0 only for the same name */
static int name_cmp(const char *x, const char *y)
{
	const char *x0 = x, *y0 = y;
	for (;; x++, y++) {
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
		int d = up(*x) - up(*y);
		if (d)
			return d;
		if (!*x)
			return strcmp(x0, y0);
	}
}

/* Listing for browsing: names packed in a pool, sorted index. A folder with more names than fit is
 * shown in windows; moving past either end reads the next one. */
#define MAXENT 512
#define POOL 7200
static char pool[POOL];
static uint16_t ent[MAXENT]; /* pool offset; the first byte there is the kind */
/* kinds, in the order shown: folder, song, tile for the songs beside the folders, the recordings */
enum { K_DIR = 'd', K_SONG = 'f', K_LOOSE = 'l', K_REC = 'r' };
static uint32_t used;
static int win_at, win_all; /* names before this window; in the whole folder */
static int grid, loose; /* showing folder tiles; showing the songs that lie outside any folder */
#define KIND(i) (pool[ent[i]])
#define ISDIR(i) (KIND(i) == K_DIR)
#define NAME(i) (&pool[ent[i] + 1])

static DIR dir;
static FILINFO fno;
static char scratch[300];         /* a path or name on its way into the next call */
static char name_a[258], name_b[258]; /* while a folder is being read */

/* A card that no longer answers has been pulled out: say so instead of showing an empty folder. */
static int dir_open(const char *path)
{
	FRESULT fr = f_opendir(&dir, path);
	if (fr == FR_DISK_ERR) /* the next call starts the card anew */
		fr = f_opendir(&dir, path);
	if (fr == FR_DISK_ERR || fr == FR_NOT_READY || fr == FR_INVALID_OBJECT || fr == FR_NOT_ENABLED || fr == FR_NO_FILESYSTEM)
		mounted = 0;
	return fr == FR_OK;
}

/* next folder or playable file; 0 = end */
static int next_entry(void)
{
	while (f_readdir(&dir, &fno) == FR_OK && fno.fname[0]) {
		wdt_feed();
		player_fill();
		if (fno.fname[0] == '.' || (fno.fattrib & (AM_HID | AM_SYS)))
			continue;
		if ((fno.fattrib & AM_DIR) || player_supported(fno.fname))
			return 1;
	}
	return 0;
}

static void covers_forget(void);
static int cov_half; /* kept covers are of the half size; -1 = keep none */
static int at_top(void) { return !strcmp(cwd, "/Music") || !strcmp(cwd, "/"); }

static int ent_cmp(const char *a, const char *b) { return *a != *b ? *a - *b : name_cmp(a + 1, b + 1); }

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

/* Files the name in fno under its place; when space runs out the names furthest from the start of the
 * window (its end when reading backwards) make room. */
static void ent_add(int back)
{
	char *e = name_a, *limit = name_b; /* limit: nothing from here on fits any more */
	int n = (int)strlen(fno.fname) + 2;
	e[0] = (fno.fattrib & AM_DIR) ? K_DIR : K_SONG;
	memcpy(e + 1, fno.fname, (size_t)n - 1);
	if (!nent)
		limit[0] = 0;
	if (limit[0] && (ent_cmp(e, limit) < 0) == back)
		return;
	while (nent == MAXENT - 2 || used + (uint32_t)n > POOL - 40) { /* room for the two extra tiles */
		int far = back ? 0 : nent - 1;
		if ((ent_cmp(e, &pool[ent[far]]) < 0) == back) {
			strcpy(limit, e);
			return;
		}
		strcpy(limit, &pool[ent[far]]);
		ent_drop(far);
	}
	memcpy(&pool[used], e, (size_t)n);
	int lo = 0, hi = nent++;
	while (lo < hi) {
		int m = (lo + hi) / 2;
		if (ent_cmp(e, &pool[ent[m]]) < 0)
			hi = m;
		else
			lo = m + 1;
	}
	memmove(&ent[lo + 1], &ent[lo], (size_t)(nent - 1 - lo) * sizeof(ent[0]));
	ent[lo] = (uint16_t)used;
	used += (uint32_t)n;
}

static void ent_tile(const char *s)
{
	strcpy(&pool[used], s);
	ent[nent++] = (uint16_t)used;
	used += strlen(s) + 1;
}

/* Reads the folder: the names from `from` on (0 = the first), or with back those before it (0 = the
 * last). The top level shows folders only; songs lying beside them get a tile of their own. */
static void load_window(const char *from, int back)
{
	int files = 0, before = 0, first = at_top() && !loose;
	used = 0;
	grid = nent = sel = top = win_at = win_all = 0;
	covers_forget();
	if (!mounted || !dir_open(cwd))
		return;
	while (next_entry()) {
		if (fno.fattrib & AM_DIR) {
			if (loose || (first && !strcmp(cwd, "/") && (!strcmp(fno.fname, "Style") || !strcmp(fno.fname, REC_DIR + 1))))
				continue;
		} else {
			files++;
			if (first)
				continue;
		}
		win_all++;
		if (from) {
			int d = *from != ((fno.fattrib & AM_DIR) ? K_DIR : K_SONG) ? *from == K_SONG ? -1 : 1 : name_cmp(fno.fname, from + 1);
			before += d < 0;
			if ((d < 0) != back)
				continue;
		}
		ent_add(back);
	}
	f_closedir(&dir);
	win_at = !back ? before : (from ? before : win_all) - nent;
	if (first && win_at + nent == win_all) {
		if (files)
			ent_tile(nent ? "lOther songs" : "lAll songs");
		if (mounted && dir_open(REC_DIR)) {
			while (next_entry())
				if (!(fno.fattrib & AM_DIR)) {
					ent_tile("rRecordings");
					break;
				}
			f_closedir(&dir);
		}
	}
	grid = nent && (first || !files);
}

static void load_dir(void) { load_window(0, 0); }

/* one step past the end of a window; 0 = there is no other */
static int window_step(int d)
{
	int last = nent - 1;
	while (last > 0 && KIND(last) > K_SONG)
		last--;
	if (win_all <= last + 1 || !nent)
		return 0;
	if (d > 0 ? win_at + last + 1 >= win_all : !win_at) { /* around to the other end */
		load_window(0, d < 0);
	} else {
		strcpy(scratch, &pool[ent[d > 0 ? last : 0]]);
		load_window(scratch, d < 0);
		if (d > 0 && nent > 1)
			sel = 1; /* the window starts with the row we came from */
	}
	if (d < 0 && nent)
		sel = nent - 1;
	return 1;
}

static uint32_t rnd(void)
{
	static uint32_t x;
	x = x ? x : cycles() | 1;
	x ^= x << 13;
	x ^= x >> 17;
	return x ^= x << 5;
}

/* Finds the neighbours of play_name in play_dir by reading the folder once: no list in memory, so
 * any number of songs works and browsing elsewhere does not disturb playback. */
enum { PICK_NEXT, PICK_PREV, PICK_SHUFFLE, PICK_UNSHUFFLE, PICK_NONE };
static int np_idx, np_total;
static int np_bar[NBANDS]; /* the measured pitches, falling slowly */

static struct round round_now;

/* The shuffled order counts the songs as the folder lists them: read it again up to the chosen one. */
static int pick_shuffled(int cur, int step, int wrap)
{
	int n = 0, want = (int)round_step(&round_now, rnd(), (uint32_t)np_total, (uint32_t)cur, step, wrap);
	if (want < 0 || !dir_open(play_dir))
		return 0;
	while (next_entry())
		if (!(fno.fattrib & AM_DIR) && n++ == want) {
			strcpy(play_name, fno.fname);
			f_closedir(&dir);
			return 1;
		}
	f_closedir(&dir);
	return 0;
}

static int pick(int how, int wrap)
{
	char *best = name_a, *edge = name_b;
	int cur, have, have_edge, again = 0;
once_more:
	cur = have = have_edge = np_idx = np_total = 0;
	if (!dir_open(play_dir))
		return 0;
	while (next_entry()) {
		if (fno.fattrib & AM_DIR)
			continue;
		const char *s = fno.fname;
		int d = name_cmp(s, play_name);
		np_total++;
		np_idx += d < 0;
		if (!d)
			cur = np_total - 1;
		if (how == PICK_NEXT || how == PICK_PREV) {
			int sgn = how == PICK_NEXT ? 1 : -1;
			if (d * sgn > 0 && (!have || name_cmp(s, best) * sgn < 0)) {
				strcpy(best, s);
				have = 1;
			}
			if (!have_edge || name_cmp(s, edge) * sgn < 0) {
				strcpy(edge, s);
				have_edge = 1;
			}
		}
	}
	if (f_closedir(&dir) != FR_OK && !again++)
		goto once_more; /* the card failed: that was not the whole folder */
	if (how == PICK_SHUFFLE || how == PICK_UNSHUFFLE)
		return pick_shuffled(cur, how == PICK_SHUFFLE ? 1 : -1, wrap);
	if (have)
		strcpy(play_name, best);
	else if (wrap && have_edge)
		strcpy(play_name, edge);
	return have || (wrap && have_edge);
}

static void path_join(char *out, const char *dir, const char *name)
{
	size_t n = strlen(dir);
	memcpy(out, dir, n);
	if (n && out[n - 1] != '/')
		out[n++] = '/';
	strcpy(out + n, name);
}

/* for display: no leading "001 - ", no extension, "Memo 7" for a recording */
static void pretty_name(char *out, int cap, const char *name)
{
	const char *s = name, *dot = 0;
	int i = 0, n;
	if ((!memcmp(s, "MEMO", 4) || !memcmp(s, "LECT", 4)) && digit(s[4]) && digit(s[7]) && s[8] == '.') {
		for (s += 4; *s == '0'; s++)
			;
		strcpy(out, "Memo ");
		out += 5;
		cap -= 5;
	}
	while (digit(s[i]))
		i++;
	if (i && s[i] == ' ' && s[i + 1] == '-' && s[i + 2] == ' ')
		s += i + 3;
	else if (i == 3 && s[i] == ' ' && s[i + 1])
		s += i + 1;
	for (const char *p = s; *p; p++)
		if (*p == '.')
			dot = p;
	n = (int)(dot && dot > s ? (size_t)(dot - s) : strlen(s));
	if (n > cap - 1) /* never cut a character in half */
		for (n = cap - 1; n && (s[n] & 0xc0) == 0x80; n--)
			;
	memcpy(out, s, (size_t)n);
	out[n] = 0;
}

/* ---------- your own look: /Style on the card ---------- */

static char os_name[16] = OS_NAME;
static FIL wall;
static int have_wall;
static uint32_t bmp_off;
static uint8_t bmp_row[LCD_W * 3];

static int bmp_open(FIL *f, const char *path, int w, int hgt) /* 24-bit, uncompressed */
{
	uint8_t h[54];
	UINT br;
	if (f_open(f, path, FA_READ) != FR_OK)
		return 0;
	if (f_read(f, h, 54, &br) == FR_OK && br == 54 && h[0] == 'B' && h[1] == 'M' && h[18] == w && !h[19] &&
	    h[22] == hgt && !h[23] && !h[25] && h[28] == 24 && !h[30]) {
		bmp_off = h[10] | (uint32_t)h[11] << 8;
		if (f_size(f) >= bmp_off + (uint32_t)(3 * w * hgt)) /* all there */
			return 1;
	}
	f_close(f);
	return 0;
}

static int bmp_strip(FIL *f)
{
	uint16_t *p;
	UINT br;
	for (int y = LCD_H - 1; y >= 0; y--) { /* stored bottom row first: read forwards */
		if (!(p = g_line(y)))
			continue;
		uint32_t at = bmp_off + (uint32_t)(LCD_H - 1 - y) * sizeof(bmp_row);
		if ((f_tell(f) != at && f_lseek(f, at) != FR_OK) || f_read(f, bmp_row, sizeof(bmp_row), &br) != FR_OK || br != sizeof(bmp_row))
			return 0;
		for (int x = 0; x < LCD_W; x++)
			p[x] = RGB(bmp_row[3 * x + 2], bmp_row[3 * x + 1], bmp_row[3 * x]);
	}
	return 1;
}

/* Pictures built into the system (tools/mkart.py), loaded with it at the addresses in link.ld. The
 * startup picture lies in the music buffers and is gone once something plays. */
struct art { uint32_t magic, sum; uint8_t pal[256][4], px[LCD_H][LCD_W]; };
struct wall { uint32_t magic, sum; uint8_t pal[16][4], px[LCD_H][LCD_W / 2]; }; /* 2 pixels a byte */
#ifdef SIM
extern struct art art_boot;
extern struct wall art_wall;
#else
extern const struct art art_boot;   /* link.ld */
extern const struct wall art_wall;
#endif
static int have_boot_art, have_wall_art;

static int art_ok(const void *art, uint32_t size)
{
	const uint32_t *w = art;
	const uint8_t *p = art;
	uint32_t h = 2166136261u;
	if (w[0] != 0x31545241)
		return 0;
	for (uint32_t i = 8; i < size; i++)
		h = (h ^ p[i]) * 16777619u;
	return h == w[1];
}

static void art_strip(int home)
{
	uint16_t *p, pal[16];
	for (int i = 0; home && i < 16; i++)
		pal[i] = RGB(art_wall.pal[i][0], art_wall.pal[i][1], art_wall.pal[i][2]);
	for (int y = g_y0; y < g_y1; y++) {
		p = g_line(y);
		if (home) {
			for (int x = g_x0 / 2; x < (g_x1 + 1) / 2; x++) {
				uint32_t b = art_wall.px[y][x];
				p[2 * x] = pal[b & 15];
				p[2 * x + 1] = pal[b >> 4];
			}
			continue;
		}
		for (int x = 0; x < LCD_W; x++) {
			const uint8_t *c = art_boot.pal[art_boot.px[y][x]];
			p[x] = RGB(c[0], c[1], c[2]);
		}
	}
}

static int hex(int c) { return c >= '0' && c <= '9' ? c - '0' : up(c) >= 'A' && up(c) <= 'F' ? up(c) - 'A' + 10 : -1; }

/* theme.txt: lines like "accent = #ff8800" or "title = My Player" */
static void style_load(void)
{
	static const char *const key[] = { "background", "background2", "panel", "text", "dim", "accent", "accent2", "accent text" };
	uint16_t *const dst[] = { &custom_theme.bg, &custom_theme.bg2, &custom_theme.surface, &custom_theme.text, &custom_theme.dim,
		&custom_theme.accent, &custom_theme.glow, &custom_theme.sel_text };
	FIL f;
	UINT br;
	char *ln = pool, *nl; /* free at this point: the folder is read again after mounting */
	nent = 0;
	have_wall = bmp_open(&wall, "/Style/wallpaper.bmp", LCD_W, LCD_H);
	ui_custom(0);
	strcpy(os_name, OS_NAME);
	if (f_open(&f, "/Style/theme.txt", FA_READ) != FR_OK)
		return;
	FRESULT fr = f_read(&f, pool, 2000, &br);
	f_close(&f);
	if (fr != FR_OK)
		return;
	pool[br] = 0;
	for (; *ln; ln = nl) {
		for (nl = ln; *nl && *nl != '\n'; nl++)
			;
		if (*nl)
			*nl++ = 0;
		while (*ln && (signed char)*ln <= ' ') /* spaces, and the mark some editors put at the start of a file */
			ln++;
		char *v = strchr(ln, '=');
		if (!v)
			continue;
		char *e = v++;
		while (e > ln && e[-1] <= ' ')
			e--;
		*e = 0;
		while (*v == ' ' || *v == '\t')
			v++;
		for (e = v + strlen(v); e > v && (uint8_t)e[-1] <= ' ';)
			*--e = 0;
		if (!strcmp(ln, "title") && *v) {
			int n = sizeof(os_name) - 1;
			strncpy(os_name, v, sizeof(os_name) - 1);
			while (strlen(v) > (size_t)n && (v[n] & 0xc0) == 0x80) /* no half character at the end */
				n--;
			os_name[n] = 0;
			continue;
		}
		if (*v == '#')
			v++;
		uint32_t c = 0;
		int n = 0;
		for (; hex(v[n]) >= 0; n++)
			c = c << 4 | (uint32_t)hex(v[n]);
		for (unsigned i = 0; n == 6 && i < sizeof(dst) / sizeof(dst[0]); i++)
			if (!strcmp(ln, key[i])) {
				*dst[i] = RGB(c >> 16 & 255, c >> 8 & 255, c & 255);
				custom_theme.sel = custom_theme.accent;
				ui_custom(1);
			}
	}
}

static int try_mount(void)
{
	mounted = 0;
	have_wall = 0;
	cov_half = -1;
	disk_forget(0);
	FRESULT fr = f_mount(&card_fs, "", 1);
	if (fr != FR_OK) { /* a card nobody can read: the built-in storage is still there */
		disk_forget(1);
		fr = f_mount(&card_fs, "", 1);
	}
	tele.mount = fr;
	mounted = fr == FR_OK;
	if (mounted) {
		style_load();
		settings_load();
	}
	ui_custom_done();
	return mounted;
}

/* ---------- shared drawing ---------- */

static char toast[40];
static uint32_t toast_t, vol_t, scroll_t, jump_t;
static int vol_on, jump_on; /* jump_on: the position is shown while scrolling fast */

static void overlay(void)
{
	char b[24];
	if (vol_on) {
		num_str(b, (uint32_t)vol);
		g_rect(0, 0, LCD_W, HDR_H, T->surface);
		g_icon(&s_vol, 6, 3, T->accent);
		g_rrect(24, 6, 76, 6, 3, T->bg);
		g_rrect(24, 6, 76 * vol / VOLMAX, 6, 3, T->accent);
		g_text(&f_body, 122 - g_width(&f_body, b), 2, b, T->text);
	} else if (toast[0]) {
		ui_message(toast);
	}
	if (jump_on) {
		num_str(b, (uint32_t)(win_at + sel + 1));
		strcpy(b + strlen(b), " / ");
		num_str(b + strlen(b), (uint32_t)win_all);
		g_rrect(14, 64, 100, 32, 10, T->surface);
		ui_center(70, &f_bold, b, T->text);
	}
}

/* reconnecting is not counted: it goes on in the background and lets the screen go dark */
static int busy_bt(void) { return bt_state == BT_STARTING || bt_state == BT_SCANNING || (bt_state == BT_CONNECTING && !bt_retry); }
static int forgot; /* the connection that is ending belongs to a forgotten device */
static int bt_auto_scan; /* 1 = look for a first device; 2 = not looked for since the last was forgotten */
static int bt_failed; /* the last try to connect did not work: the Bluetooth screen says what to do */

/* three dots, one lit in turn */
static void dots(int x, int y, uint16_t on, uint16_t off)
{
	int k = (int)(clock_ms() / 300 % 3);
	for (int i = 0; i < 3; i++)
		g_rrect(x + i * 6, y, 4, 4, 2, i == k ? on : off);
}

#define NP_COUNT 36 /* Now playing: the song's number begins here, after the two signs */

/* stays in the header until the headphones are back or the user has decided */
static void away_banner(void)
{
	int busy = bt_retry || bt_state == BT_CONNECTING || bt_state == BT_STARTING;
	if (!bt_away || (!busy && bt_away != BTA_LOST))
		return;
	int x = np_open ? NP_COUNT : 0; /* the order of play and the battery stay in sight */
	g_rect(x, 0, 102 - x, HDR_H, T->surface);
	g_text(&f_body, x + 4, 2, x ? busy ? "Waiting" : "Signal lost" : busy ? bt_away == BTA_LOST ? "Reconnecting" : "Connecting" : "Headphones lost", T->text);
	if (busy)
		dots(84, 8, T->accent, g_mix(T->surface, T->accent, 6));
}

/* ---------- home ---------- */

static int np_sec, np_fill;
static const char *np_title(void) { return playing && player_title[0] ? player_title : np_name; }

static const struct { const struct icon *i; const char *name; uint8_t x, y, w, h; } tiles[NHOME] = {
	{ &i_music, "Music", 2, 20, 56, 60 },  { &i_bt, "Bluetooth", 61, 20, 65, 60 }, { &i_now, "Now playing", 3, 83, 122, 35 },
	{ &i_mic, "Recorder", 3, 121, 29, 26 }, { &i_theme, "Style", 34, 121, 29, 26 },
	{ &i_gear, "Settings", 65, 121, 29, 26 }, { &i_power, "Power", 96, 121, 29, 26 },
};

static void tile(int i, int icon_x, int icon_y)
{
	int s = i == sel;
	g_alpha = !s && (have_wall || (have_wall_art && !theme_idx)) ? 10 : 16;
	g_rrect(tiles[i].x, tiles[i].y, tiles[i].w, tiles[i].h, i < H_REC ? 10 : 8, s ? T->accent : T->surface);
	g_alpha = 16;
	if (i == H_NOW && sounding()) { /* small bars that follow the sound */
		for (int k = 0; k < 4; k++) {
			int h = 4 + (np_bar[k * 5 + 1] + np_bar[k * 5 + 3]) * 9 / 255;
			g_rrect(12 + k * 5, 100 - h / 2, 3, h, 1, s ? T->sel_text : T->accent);
		}
		return;
	}
	g_floor = s ? 5 : 0; /* the icon's glow would look like dirt on the highlight */
	g_icon(tiles[i].i, tiles[i].x + icon_x, tiles[i].y + icon_y, s ? T->sel_text : T->accent);
	g_floor = 0;
}

static const char *bt_word(void)
{
	return bt_state == BT_CONNECTED ? bt_devs[bt_cur].name : bt_retry ? "Waiting" : bt_state == BT_CONNECTING ? "Connecting"
		: bt_state == BT_OFF ? "Off" : bt_state == BT_ERROR ? "Error" : "On";
}

static void scene_home(void)
{
	ui_status(os_name, T->dim);
	for (int i = 0; i < 2; i++) {
		int x = tiles[i].x, w = tiles[i].w, s = i == sel, sw;
		const char *sub = i == H_MUSIC ? (!mounted ? "No card" : disk_builtin() ? "Built-in" : "SD card") : bt_word();
		tile(i, w / 2 - 16, 1);
		g_text(&f_body, x + (w - g_width(&f_body, tiles[i].name)) / 2, 49, tiles[i].name, s ? T->sel_text : T->text);
		sw = g_width(&f_body, sub);
		ui_text(&f_body, sw > w - 8 ? x + 4 : x + (w - sw) / 2, 63, w - 8, sub, s ? T->sel_text : T->dim, s);
	}
	int s = sel == H_NOW, has = playing || play_name[0];
	tile(H_NOW, 5, 5);
	ui_text(&f_body, 39, 85, 81, has ? np_title() : "Nothing yet", s ? T->sel_text : T->text, s);
	ui_text(&f_body, 39, 100, 81, !has ? "Pick a song" : !playing ? "Continue" : np_paused ? "Paused" : "Now playing", s ? T->sel_text : T->dim, 0);
	for (int i = H_REC; i <= H_POWER; i++)
		tile(i, 3, 1);
	if (sel >= H_REC) {
		int w = g_width(&f_body, tiles[sel].name), x = tiles[sel].x + 14 - w / 2;
		g_text(&f_body, x < 4 ? 4 : x > LCD_W - 4 - w ? LCD_W - 4 - w : x, 145, tiles[sel].name, T->text);
	}
}

static void home_key(int k)
{
	static int col; /* remembers which of the two big tiles we came from */
	if (sel <= H_BT)
		col = sel;
	switch (k) {
	case KEY_NEXT: sel = (sel + 1) % NHOME; break;
	case KEY_PREV: sel = (sel + NHOME - 1) % NHOME; break;
	case KEY_DOWN: sel = sel <= H_BT ? H_NOW : sel == H_NOW ? H_REC + col * 2 : col; break;
	case KEY_MENU: sel = sel <= H_BT ? H_REC + col * 2 : sel == H_NOW ? col : H_NOW; break;
	}
}

/* ---------- lists ---------- */

struct item { const struct icon *icon; const char *label, *meta; int busy; const struct theme *swatch; };
#define NSETTINGS 13
static int sleep_i; /* minutes / 15, 3 = 60 */
static uint32_t sleep_t;
static int ask_usb; /* what S_ASK asks about: 1 = USB recovery, 0 = the original system */
static const char *const repeat_name[NREPEAT] = { "Off", "All", "One" };
static const struct icon *const repeat_icon[NREPEAT] = { &s_once, &s_repeat, &s_repeat1 };
static const char *const off_name[NSCROFF] = { "No", "15 s", "30 s", "60 s" };
static const uint8_t off_secs[NSCROFF] = { 0, 15, 30, 60 };

static int bt_ready(void) { return bt_state >= BT_IDLE && bt_state <= BT_CONNECTED; }

static uint32_t sleep_left(void) /* ms */
{
	uint32_t all = (sleep_i == 3 ? 60u : (uint32_t)sleep_i * 15u) * 60000u, gone = clock_ms() - sleep_t;
	return gone < all ? all - gone : 0;
}

static int list_count(void)
{
	switch (screen) {
	case S_MUSIC: return nent;
	case S_BT: return bt_ready() ? bt_ndev + 2 : 1; /* switch, devices, search */
	case S_DEV:
	case S_ASK:
	case S_OUT: return 2;
	case S_SONG: return 4;
	case S_STYLE: return ui_nthemes();
	default: return NSETTINGS;
	}
}

static int grid_on(void) { return screen == S_MUSIC && grid; }

static void list_item(int i, struct item *it, char *buf)
{
	it->icon = 0;
	it->swatch = 0;
	it->meta = "";
	it->busy = 0;
	switch (screen) {
	case S_MUSIC:
		if (ISDIR(i)) {
			it->icon = &s_folder;
			buf = NAME(i);
		} else {
			pretty_name(buf, 64, NAME(i));
			if (playing && !strcmp(NAME(i), play_name) && !strcmp(cwd, play_dir))
				it->icon = np_paused ? &s_pause : &s_play;
		}
		it->label = buf;
		break;
	case S_BT:
		if (i == 0) {
			it->label = "Bluetooth";
			it->meta = bt_state == BT_OFF ? "Off" : bt_state == BT_ERROR ? "Error" : bt_state == BT_STARTING ? "" : "On";
			it->busy = bt_state == BT_STARTING;
		} else if (i <= bt_ndev) {
			it->icon = i - 1 == bt_cur && bt_state == BT_CONNECTED ? &s_check : &s_bt;
			it->label = bt_devs[i - 1].name;
			it->busy = i - 1 == bt_cur && bt_state == BT_CONNECTING;
		} else {
			it->icon = &s_find;
			it->label = bt_state == BT_SCANNING ? "Searching" : "Find devices";
			it->busy = bt_state == BT_SCANNING;
		}
		break;
	case S_DEV:
		it->label = i ? "Forget device" : dev == bt_cur && bt_state == BT_CONNECTED ? "Disconnect" : "Connect";
		break;
	case S_OUT:
		it->icon = i ? &s_vol : &s_bt;
		it->label = i ? "Use speaker" : bt_retry ? "Keep waiting" : "Reconnect";
		break;
	case S_STYLE:
		it->icon = i == theme_idx ? &s_check : 0;
		it->swatch = ui_theme(i);
		it->label = ui_theme(i)->name;
		break;
	case S_ASK:
		it->icon = i ? &s_check : &s_back;
		it->label = i ? "Yes, go there" : "Cancel";
		break;
	case S_SONG:
		if (i == 3) {
			it->icon = &s_folder;
			it->label = "Show in folder";
			break;
		}
		__attribute__((fallthrough)); /* the first three settings */
	default: {
		const char *const lbl[NSETTINGS] = { "Shuffle", "Repeat", "Sleep", "Brightness", "Screen off", "Pause when unplugged", "Bluetooth at start",
			"Battery", disk_builtin() ? "Built-in" : "SD card", "Version", "Original system", "USB recovery", "Sounds" };
		static const struct icon *const ic[NSETTINGS] = { &s_order, &s_once, &s_moon, &s_sun, &s_screen, &s_pause, &s_bt, &s_bolt, &s_card, &s_info,
			&s_info, &s_usb, &s_vol };
		it->icon = i == 0 && shuffle ? &s_shuffle : i == 1 ? repeat_icon[repeat] : ic[i];
		it->label = lbl[i];
		it->meta = buf;
		switch (i) {
		case 0: it->meta = shuffle ? "On" : "Off"; break;
		case 1: it->meta = repeat_name[repeat]; break;
		case 2:
			strcpy(buf, "Off");
			if (sleep_i) {
				num_str(buf, (sleep_left() + 59999) / 60000);
				strcpy(buf + strlen(buf), " min");
			}
			break;
		case 3: num_str(buf, (uint32_t)backlight); break;
		case 4: it->meta = off_name[scr_off]; break;
		case 5: it->meta = jack_guard ? "On" : "Off"; break;
		case 6: it->meta = bt_auto ? "On" : "Off"; break;
		case 7:
			if (usb_powered()) {
				it->meta = "USB";
			} else {
				num_str(buf, (uint32_t)battery_level() * 20);
				strcpy(buf + strlen(buf), "%");
			}
			break;
		case 8:
			if (!mounted) {
				strcpy(buf, "None "); /* and why the built-in storage is not used either */
				num_str(buf + 5, (uint32_t)nand_state);
				strcpy(buf + strlen(buf), "-");
				num_str(buf + strlen(buf), tele.mount);
			} else {
				num_str(buf, ((disk_builtin() ? disk_builtin() : sd_sectors) / 1000 * 512 + 500000) / 1000000);
				strcpy(buf + strlen(buf), " GB");
			}
			break;
		case 9: it->meta = VERSION; break;
		case 12: it->meta = chime_off ? "Off" : "On"; break;
		default: it->meta = "";
		}
	}
	}
}

/* where the label of row i ends: value, dots or colors follow */
static int label_w(const struct item *it)
{
	int mw = it->busy ? (it->icon ? 0 : 16) : it->swatch ? 22 : g_width(&f_body, it->meta);
	return (mw ? 111 - mw : 116) - (it->icon || screen == S_STYLE ? 27 : 11);
}

/* Songs that start alike would look the same: returns where the part that tells this one from its
 * neighbours begins (at a word), or 0 when the difference is in sight anyway. */
static int differs_at(int i, const char *s, int w)
{
	char o[64];
	int most = 0;
	for (int d = -1; d <= 1; d += 2) {
		int n = 0, word = 0;
		if (i + d < 0 || i + d >= nent || KIND(i + d) != K_SONG)
			continue;
		pretty_name(o, sizeof(o), NAME(i + d));
		for (; s[n] && s[n] == o[n]; n++)
			if (s[n] == ' ')
				word = n + 1;
		if (s[n] && word > most)
			most = word;
	}
	if (most) {
		memcpy(o, s, (size_t)most);
		o[most] = 0;
		if (g_width(&f_body, o) < w - 24)
			most = 0;
	}
	return most;
}

/* what to do next, below a short list */
static void bt_help(int n)
{
	const char *a, *b;
	if (screen == S_OUT) {
		a = "The music waits";
		b = "for the headphones";
	} else if (bt_ready() && n <= 4 && bt_state != BT_CONNECTED && bt_state != BT_CONNECTING && (bt_failed || bt_state == BT_SCANNING || !bt_ndev)) {
		int known = sel && sel <= bt_ndev && bt_devs[sel - 1].paired, none = bt_state == BT_IDLE && !bt_ndev && !bt_auto_scan;
		a = bt_failed ? known ? "Switch them on," : "Set pairing mode," : none ? "Nothing found. Use" : "Put headphones in";
		b = bt_failed ? "then press Play" : "pairing mode";
	} else if (n <= 4 && bt_state == BT_CONNECTED) {
		a = "To disconnect,";
		b = "press Play on it";
	} else {
		return;
	}
	ui_center(118, &f_body, a, T->dim);
	ui_center(134, &f_body, b, T->dim);
}

static int glide;

static void scene_list(void)
{
	static const char *const none[2][3] = { { "No microSD card", "Insert one, then", "press Play" },
		{ "No songs here", "Only MP3 and WAV", "files can be played" } };
	int n = list_count();
	const char *t = screen == S_STYLE ? "Style" : screen == S_SETTINGS ? "Settings" : screen == S_BT ? "Bluetooth"
		: screen == S_DEV ? bt_devs[dev].name : screen == S_OUT ? "Play on" : screen == S_SONG ? "This song" : screen == S_ASK ? "Are you sure?" : loose ? "Songs"
		: !strcmp(cwd, REC_DIR) ? "Recordings" : strcmp(cwd, "/") ? strrchr_last(cwd) : "Music";
	ui_status(t, T->dim);
	if (screen == S_ASK) {
		ui_center(90, &f_body, ask_usb ? "For a computer with" : "To come back here,", T->text);
		ui_center(106, &f_body, ask_usb ? "the repair program" : "switch off and on", T->text);
	}
	if (screen == S_MUSIC && !n) {
		g_icon(&i_music, 48, 44, T->accent);
		for (int i = 0; i < 3; i++)
			ui_center(80 + i * 16, &f_body, none[mounted][i], i ? T->dim : T->text);
	}
	if (screen == S_BT && (bt_state == BT_OFF || bt_state == BT_ERROR)) {
		const char *a = bt_state == BT_OFF ? "Press Play to" : "No answer", *b = bt_state == BT_OFF ? "switch it on" : "Play: try again";
		g_icon(&i_bt, 48, 62, T->accent);
		ui_center(98, &f_body, a, T->dim);
		ui_center(113, &f_body, b, T->dim);
	}
	if (screen == S_BT || screen == S_OUT)
		bt_help(n);
	if (n)
		ui_mark(ROW_Y0 + (sel - top) * ROW_H - glide);
	for (int i = top; i < n && i < top + ROWS; i++) {
		char buf[64];
		struct item it;
		int y = ROW_Y0 + (i - top) * ROW_H, s = i == sel, w, cut = 0;
		if (!g_hit(y, 21))
			continue;
		list_item(i, &it, buf);
		uint16_t c = s ? T->sel_text : T->dim;
		w = label_w(&it);
		if (screen == S_MUSIC && !s && KIND(i) == K_SONG && g_width(&f_body, it.label) > w)
			cut = differs_at(i, it.label, w);
		if (it.busy || it.swatch || cut) {
			int x = it.icon || screen == S_STYLE ? 27 : 11;
			if (it.icon && it.busy) /* in place of the icon, so that the name keeps its room */
				dots(7, y + 8, s ? T->sel_text : T->accent, g_mix(s ? T->sel : T->bg, c, 6));
			else if (it.icon)
				g_icon(it.icon, 11, y + 4, s ? T->sel_text : T->accent);
			ui_text(&f_body, x, y + 2, cut ? w / 2 - 6 : w, it.label, s ? T->sel_text : T->text, s);
			if (cut)
				ui_text(&f_body, x + w / 2 - 2, y + 2, w - w / 2 + 2, it.label + cut, T->text, 0);
		} else {
			ui_row(y, it.icon, it.label, it.meta, s);
		}
		if (it.busy && !it.icon)
			dots(95, y + 8, c, g_mix(s ? T->sel : T->bg, c, 6));
		else if (it.swatch) { /* the theme's own colors: background, highlight, second color */
			g_rrect(88, y + 5, 24, 11, 5, it.swatch->text);
			g_rrect(89, y + 6, 22, 9, 4, it.swatch->bg);
			g_rrect(92, y + 8, 7, 5, 2, it.swatch->accent);
			g_rrect(101, y + 8, 7, 5, 2, it.swatch->glow);
		}
	}
	if (screen == S_MUSIC ? win_all > ROWS : n > ROWS) { /* scrollbar */
		int all = screen == S_MUSIC ? win_all : n, at = screen == S_MUSIC ? win_at + top : top;
		int h = 136 * ROWS / all < 14 ? 14 : 136 * ROWS / all;
		at = at > all - ROWS ? all - ROWS : at; /* the last part of a long folder may be shorter than the screen */
		g_rrect(LCD_W - 5, 21, 3, 136, 1, T->surface);
		g_rrect(LCD_W - 5, 21 + (136 - h) * at / (all - ROWS), 3, h, 1, T->dim);
	}
}

/* ---------- folder tiles ---------- */

/* cover.bmp in a folder (96x96, 24-bit) is its picture; without one the tile shows a folder. The
 * pictures on show are kept in memory: four at half size, or a single one at full size, as blocks of 4x4
 * pixels with two colours and two bits a pixel for the mix of them. They are read a row of blocks at a
 * time between other work, so neither keys nor sound wait for the card. */
#define COVER 96
#define CSLOTS 4
#define BLOCKS (COVER / 8) /* across a tile's picture */
static struct block { uint16_t a, b; uint32_t mix; } cov_px[CSLOTS * BLOCKS * BLOCKS];
static int16_t cov_idx[CSLOTS]; /* entry + 1, negative = it has no picture */
/* The folder each slot was last read for, and whether it had no picture: finding one in a big folder takes
 * long, so it is not looked for again on the way back. */
static uint32_t cov_key[CSLOTS], cov_want;
static uint8_t cov_none[CSLOTS];
static FIL cov_f;
static int cov_now, cov_row; /* entry + 1 being read; its rows of blocks still missing */

static void covers_forget(void)
{
	memset(cov_idx, 0, sizeof(cov_idx));
	cov_now = 0;
}

static void tile_box(int i, int *x, int *y, int *w, int *h)
{
	int big = nent == 1;
	*x = big ? 10 : 3 + ((i - top) & 1) * 62;
	*y = big ? 21 : 20 + ((i - top) >> 1) * 70;
	*w = big ? 108 : 60;
	*h = big ? 133 : 68;
}

/* px: the block's first of four rows, COVER pixels each, blue green red */
static struct block squeeze(const uint8_t (*px)[3])
{
	int most = -1, at[2] = { 0, 0 }, d[3], all = 0;
	struct block k = { 0, 0, 0 };
	for (int c = 0; c < 3; c++) { /* the colours furthest apart are the two ends */
		int lo = 0, hi = 0;
		for (int i = 0; i < 16; i++) {
			int p = i / 4 * COVER + i % 4;
			lo = px[p][c] < px[lo][c] ? p : lo;
			hi = px[p][c] > px[hi][c] ? p : hi;
		}
		if (px[hi][c] - px[lo][c] > most) {
			most = px[hi][c] - px[lo][c];
			at[0] = lo;
			at[1] = hi;
		}
	}
	const uint8_t *a = px[at[0]], *b = px[at[1]];
	k.a = RGB(a[2], a[1], a[0]);
	k.b = RGB(b[2], b[1], b[0]);
	for (int c = 0; c < 3; c++) {
		d[c] = b[c] - a[c];
		all += d[c] * d[c];
	}
	for (int i = 0; i < 16 && all; i++) {
		int t = all / 2;
		for (int c = 0; c < 3; c++)
			t += 3 * d[c] * (px[i / 4 * COVER + i % 4][c] - a[c]);
		t = t < 0 ? 0 : t / all;
		k.mix |= (uint32_t)(t > 3 ? 3 : t) << 2 * i;
	}
	return k;
}

/* Is there a cover.bmp in the folder `scratch`? FatFs looks for a file in one go, which in a folder of
 * thousands lasts longer than the sound in memory. So the names are gone through one by one first.
 * 1 = yes, 0 = no, -1 = too far down to be opened while a song plays. */
static int cover_near(void)
{
	uint32_t t0 = clock_ms();
	if (f_opendir(&dir, scratch) != FR_OK)
		return 0;
	int r = 0;
	while (!r && f_readdir(&dir, &fno) == FR_OK && fno.fname[0]) {
		const char *a = fno.fname, *b = "COVER.BMP";
		wdt_feed();
		player_fill();
		while (*b && up(*a) == *b)
			a++, b++;
		if (!*a && !*b)
			r = 1;
		else if (sounding() && clock_ms() - t0 > 250)
			r = -1;
	}
	f_closedir(&dir);
	return r;
}

/* reads the next rows of a missing picture; returns the entry whose tile is to be drawn again, or -1 */
static int cover_step(void)
{
	int half = nent > 1, across = COVER / 4 >> half, i = cov_now - 1;
	UINT br;
	if (cov_now && (i < top || i >= top + CSLOTS || i >= nent))
		cov_now = 0; /* scrolled away */
	if (!cov_now) {
		for (i = top; i < nent && i < top + CSLOTS; i++)
			if (cov_idx[i % CSLOTS] != i + 1 && cov_idx[i % CSLOTS] != -(i + 1))
				break;
		if (i >= nent || i >= top + CSLOTS)
			return -1;
		cov_idx[i % CSLOTS] = (int16_t)-(i + 1);
		if (KIND(i) != K_DIR || strlen(cwd) + strlen(NAME(i)) + 12 > sizeof(scratch))
			return i;
		path_join(scratch, cwd, NAME(i));
		int k = i % CSLOTS;
		if (cov_half != half) { /* the slots lie differently */
			memset(cov_key, 0, sizeof(cov_key));
			cov_half = half;
		}
		cov_want = 2166136261u;
		for (const char *c = scratch; *c; c++)
			cov_want = (cov_want ^ (uint8_t)*c) * 16777619u;
		if (cov_key[k] == cov_want) {
			cov_idx[k] = (int16_t)(cov_none[k] ? -(i + 1) : i + 1);
			return i;
		}
		uint32_t errors = sd_errors;
		cov_key[k] = 0;
		int near = cover_near();
		if (near > 0) {
			strcpy(scratch + strlen(scratch), "/cover.bmp");
			player_fill();
		}
		if (near <= 0 || !bmp_open(&cov_f, scratch, COVER, COVER) || f_lseek(&cov_f, bmp_off) != FR_OK) {
			cov_none[k] = 1;
			cov_key[k] = near >= 0 && sd_errors == errors ? cov_want : 0;
			return i;
		}
		cov_idx[k] = cov_none[k] = 0;
		cov_now = i + 1;
		cov_row = across;
	}
	/* worked out in the drawing buffer, which is free between drawings: the stack is needed for decoding */
	uint8_t (*px)[3] = (void *)strip;
	uint16_t (*sum)[3] = (void *)(px + 4 * COVER);
	_Static_assert(sizeof(strip) >= 4 * COVER * 3 + COVER * 6, "drawing buffer");
	for (int l = 3; l >= 0; l--) { /* stored bottom row first */
		memset(sum, 0, COVER * sizeof(*sum));
		for (int n = half; n >= 0; n--) {
			player_fill();
			if (f_read(&cov_f, bmp_row, COVER * 3, &br) != FR_OK || br != COVER * 3) {
				cov_idx[i % CSLOTS] = (int16_t)-(i + 1);
				cov_now = 0;
				return i;
			}
			for (int b = 0; b < COVER * 3; b++)
				sum[b / 3 >> half][b % 3] = (uint16_t)(sum[b / 3 >> half][b % 3] + bmp_row[b]);
		}
		for (int b = 0; b < across * 4 * 3; b++)
			px[l * COVER + b / 3][b % 3] = (uint8_t)(sum[b / 3][b % 3] >> 2 * half);
	}
	cov_row--;
	for (int c = 0; c < across; c++)
		cov_px[(i % CSLOTS) * BLOCKS * BLOCKS + cov_row * across + c] = squeeze((const uint8_t (*)[3])px + c * 4);
	if (cov_row)
		return -1;
	cov_idx[i % CSLOTS] = (int16_t)cov_now;
	cov_key[i % CSLOTS] = cov_want;
	cov_now = 0;
	return i;
}

static void scene_grid(void)
{
	ui_status(at_top() && (nent == 1 || g_width(&f_body, NAME(sel)) <= 52) ? "Music" : nent == 1 ? strrchr_last(cwd) : NAME(sel), T->dim);
	for (int i = top; i < nent && i < top + CSLOTS; i++) {
		int x, y, w, h, s = i == sel, half = nent > 1, size = COVER >> half, k = i % CSLOTS;
		tile_box(i, &x, &y, &w, &h);
		if (!g_hit(y, h))
			continue;
		g_rrect(x, y, w, h, 10, s ? T->sel : T->surface);
		int px = x + 6, py = y + (half ? 4 : 6);
		if (cov_idx[k] == i + 1) {
			for (int l = 0; l < size; l++) {
				uint16_t *p = g_line(py + l);
				const struct block *b = &cov_px[k * BLOCKS * BLOCKS + (l >> 2) * (size >> 2)];
				for (int c = 0; p && c < size; c += 4, b++) {
					uint16_t mix[4] = { b->a, g_mix(b->a, b->b, 5), g_mix(b->a, b->b, 11), b->b };
					for (int n = 0; n < 4; n++)
						p[px + c + n] = mix[b->mix >> 2 * ((l & 3) * 4 + n) & 3];
				}
			}
		} else {
			g_rrect(px, py, size, size, 7, g_mix(T->surface, T->accent, s ? 2 : 4));
			if (cov_idx[k]) /* there is no picture; while it is being read the space stays plain */
				g_icon(KIND(i) == K_REC ? &i_mic : ISDIR(i) ? &i_folder : &i_music, px + size / 2 - (KIND(i) == K_REC ? 12 : 16),
				       py + size / 2 - (KIND(i) == K_REC ? 12 : 16), s ? T->text : T->accent);
		}
		int tw = g_width(&f_body, NAME(i)), room = w - 8;
		ui_text(&f_body, tw > room ? x + 4 : x + w / 2 - tw / 2, y + h - (half ? 16 : 24), room, NAME(i), s ? T->sel_text : T->text, s);
	}
	if (nent > CSLOTS) {
		int rows = (nent + 1) / 2, h = 136 * 2 / rows < 14 ? 14 : 136 * 2 / rows;
		g_rrect(LCD_W - 2, 21 + (136 - h) * (top / 2) / (rows - 2), 2, h, 1, T->dim);
	}
}

/* ---------- now playing ---------- */

static void viz_begin(void) { viz_frame(np_bar, np_fill * 256 / (LCD_W - 16), np_paused); }

static void scene_playing(void)
{
	char a[24], b[16];
	uint16_t *p;
	for (int y = g_y0 > VIZ_TOP ? g_y0 : VIZ_TOP; y < VIZ_END && (p = g_line(y)); y++)
		viz_row(y, p);
	if (g_hit(0, HDR_H)) {
		int end = ui_status("", T->dim);
		g_icon(shuffle ? &s_shuffle : &s_order, 5, 4, shuffle ? T->accent : T->dim);
		g_icon(repeat_icon[repeat], 19, 4, repeat ? T->accent : T->dim);
		num_str(b, (uint32_t)np_total);
		for (int form = 0; form < 3; form++) { /* "1 / 9", or closer, or the number alone: what there is room for */
			num_str(a, (uint32_t)np_idx + 1);
			if (form < 2) {
				strcpy(a + strlen(a), form ? "/" : " / ");
				strcpy(a + strlen(a), b);
			}
			if (g_width(&f_body, a) <= end - NP_COUNT)
				break;
		}
		ui_text(&f_body, NP_COUNT, 2, end - NP_COUNT, a, T->dim, 0);
	}
	if (!g_hit(126, LCD_H - 126))
		return;
	int tw = g_width(&f_bold, np_title());
	ui_text(&f_bold, tw > LCD_W - 12 ? 6 : 64 - tw / 2, 126, LCD_W - 12, np_title(), T->text, !np_paused);
	if (!g_hit(144, 16))
		return;
	time_str(a, player_secs);
	time_str(b, player_total_secs);
	int x = player_total_secs < 6000 ? 5 : 2; /* 100 minutes and more need the room */
	g_text(&f_body, x, 144, a, T->dim);
	if (player_total_secs) /* only once it is known */
		g_text(&f_body, LCD_W - x - g_width(&f_body, b), 144, b, T->dim);
	g_icon(&s_prev, 40, 146, T->accent);
	g_icon(np_paused ? &s_play : &s_pause, 58, 146, T->text);
	g_icon(&s_next, 76, 146, T->accent);
}

/* ---------- one scene for everything ---------- */

static void scene(void)
{
	if (!np_open && screen == S_HOME && have_wall)
		have_wall = bmp_strip(&wall);
	if (have_wall_art && !theme_idx && (np_open || (screen == S_HOME && !have_wall)))
		art_strip(1); /* belongs to the default theme */
	else if (np_open || screen != S_HOME || !have_wall)
		g_grad(T->bg, T->bg2);
	if (np_open)
		scene_playing();
	else if (screen == S_HOME)
		scene_home();
	else if (screen == S_MUSIC && grid)
		scene_grid();
	else
		scene_list();
	away_banner();
	overlay();
}

static void draw_box(int x, int y, int w, int h)
{
	int was = have_wall;
	if (dark || screen == S_REC)
		return;
	gfx_box(scene, x, y, w, h);
	if (was != have_wall) /* it could not be read any more: the built-in one everywhere */
		gfx_box(scene, 0, 0, LCD_W, LCD_H);
}

/* The devices can go at any moment, during anything that lets the sound go on */
static HICODE void bt_list(void)
{
	if (screen == S_DEV && dev >= bt_ndev)
		screen = S_BT;
	if (screen == S_BT && sel >= list_count())
		sel = list_count() - 1;
	if (screen == S_BT && top > sel)
		top = sel;
}

static void draw(int y, int h)
{
	bt_list();
	draw_box(0, y, LCD_W, h);
}
static int glide; /* the highlight is this many pixels short of its row; a full redraw ends that */
static void draw_screen(void)
{
	glide = 0;
	if (np_open)
		viz_begin();
	draw(0, LCD_H);
}

static void show_toast(const char *s)
{
	strncpy(toast, s, sizeof(toast) - 1);
	toast_t = clock_ms();
	vol_on = 0;
	draw(0, HDR_H);
}

static void show_volume(void)
{
	toast[0] = 0;
	vol_on = 1;
	vol_t = clock_ms();
	draw(0, HDR_H);
}

static void volume_step(int d)
{
	vol += d;
	vol = vol < 0 ? 0 : vol > VOLMAX ? VOLMAX : vol;
	if (bt_state != BT_CONNECTED)
		wired_vol = vol;
	apply_volume();
	show_volume();
}

int recapp_volume(int step)
{
	volume_step(step);
	vol_on = 0;
	return vol;
}

/* ---------- Bluetooth events ---------- */

static uint32_t wake_t, hand_t; /* the screen was last needed; a button was last pressed */
static int dim_to = -1; /* the backlight is on its way down to off */
static int req, stop_req, open_rec, cut_song; /* what to do once the player returns */
static int bt_auto_sel;  /* move the highlight to: 1 = a known device, 2 = the first new one */
static int bt_resume;    /* the pause came from losing the headphones: go on when they are back */
static int remote;       /* the injected key is meant for the player, whatever the screen shows */
static int remote_next;  /* ..and this one is still to be injected */
static int from_screen, from_sel, from_top; /* what lies under a choice opened over Now playing */

static void play_request(const char *d, const char *name, uint32_t pos, uint32_t secs);

/* Over Now playing: the song's options, or (S_OUT), when Play is pressed while the headphones are away, whether to
 * wait for them or use the speaker on purpose. */
static void over_open(int s)
{
	from_screen = screen;
	from_sel = sel;
	from_top = top;
	screen = s;
	sel = top = np_open = ui_scroll = 0;
	draw_screen();
}

static void over_close(void)
{
	screen = from_screen;
	sel = from_sel;
	top = from_top;
	if (screen != S_HOME && sel >= list_count()) /* the list may have become shorter */
		sel = top = 0;
	np_open = playing;
	ui_scroll = 0;
	draw_screen();
}

static int known_row(void)
{
	for (int i = 0; i < bt_ndev; i++)
		if (!memcmp(bt_devs[i].addr, bt_last, 6))
			return i + 1;
	return bt_ndev ? 1 : 0;
}

static void light_up(void)
{
	wake_t = clock_ms();
	int was = dark;
	dark = 0;
	if (was)
		draw_screen();
	if (was || dim_to >= 0)
		backlight_on((uint8_t)backlight);
	dim_to = -1;
}

static void bt_events(void)
{
	int e;
	while ((e = bt_event()) != BTE_NONE) {
		switch (e) {
		case BTE_CONNECTED:
		case BTE_BACK:
			bt_failed = 0;
			if (bt_state != BT_CONNECTED) /* gone again already */
				break;
			apply_volume();
			if (screen == S_OUT)
				over_close();
			show_toast("Connected");
			if (e == BTE_CONNECTED)
				settings_save();
			else if (bt_resume && playing && np_paused)
				remote_next = KEY_PLAY;
			bt_resume = 0;
			break;
		case BTE_LOST:
		case BTE_OFF:
		case BTE_MOVED:
			remote_next = 0;
			vol = wired_vol;
			apply_volume();
			if (e == BTE_LOST)
				light_up();
			if (e != BTE_MOVED && !forgot)
				show_toast(e == BTE_LOST ? "Headphones lost" : "Disconnected");
			forgot = 0;
			break;
		case BTE_FAILED:
			bt_failed = 1;
			show_toast("Couldn't connect");
			break;
		case BTE_GIVEUP:
			if (!playing) { /* nothing is waiting for them */
				bt_stop();
				show_toast("Headphones lost");
			} else {
				light_up();
				if (np_open && np_paused)
					over_open(S_OUT);
			}
			break;
		case BTE_VOLUME:
			if (bt_state == BT_CONNECTED) {
				vol = (bt_vol * VOLMAX + 63) / 127;
				show_volume();
			}
			break;
		}
	}
}

static void bt_tick(void)
{
	static uint32_t seen, spin;
	static int had_abs;
	bt_poll();
	bt_events();
	int k = bt_key();
	if (bt_abs != had_abs) { /* headphones reported their volume: follow it instead of jumping to ours */
		had_abs = bt_abs;
		if (bt_abs) {
			audio_volume(0xbe);
			vol = (bt_vol * VOLMAX + 63) / 127;
			if (!vol) { /* connected but mute would look broken; the original system does the same */
				vol = wired_vol;
				apply_volume();
			}
			if (vol_on)
				draw(0, HDR_H);
		}
	}
	if (k)
		remote_next = k;
	if (remote_next && !key_inject) {
		if (playing)
			key_inject = (uint32_t)(remote = remote_next);
		else if (remote_next == KEY_PLAY && play_name[0] && mounted && !req)
			play_request(play_dir, play_name, play_pos, play_secs);
		remote_next = 0;
	}
	if (bt_auto_scan == 1 && bt_state == BT_IDLE && bt_idle_ms() > 600) { /* switched on, nothing known */
		bt_auto_scan = 0;
		if (!bt_ndev && screen == S_BT) {
			bt_auto_sel = 2;
			bt_scan();
		}
	}
	if (bt_auto_sel && screen == S_BT)
		for (int i = 0; i < bt_ndev; i++)
			if (bt_auto_sel == 1 || !bt_devs[i].paired) {
				sel = bt_auto_sel == 1 ? known_row() : i + 1;
				if (sel >= top + ROWS)
					top = sel - ROWS + 1;
				bt_auto_sel = 0;
				bt_rev++;
				break;
			}
	uint32_t now = clock_ms();
	int waiting = bt_away && (bt_retry || bt_state == BT_CONNECTING || bt_state == BT_STARTING);
	if (bt_rev != seen || (now - spin > 300 && (waiting || (busy_bt() && screen == S_BT && !np_open)))) {
		int list = bt_rev != seen;
		seen = bt_rev;
		spin = now;
		if (np_open)
			draw(0, HDR_H);
		else if (screen == S_BT || (list && (screen == S_HOME || screen == S_OUT || screen == S_DEV)))
			draw_screen();
		else if (list || waiting)
			draw(0, HDR_H);
	}
}

/* Endurance test: the player's screen stays on and the last chosen song and what follows it play on
 * and on, through whatever is connected; a pause (the jack was used) ends by itself.
 * It keeps out of the way for a minute after a button, so that the menus can be used. */
static void soak_tick(uint32_t now)
{
	static uint32_t t;
	wake_t = now;
	sleep_i = 0;
	if (now - t < 2000 || (hand_t && now - hand_t < 60000))
		return;
	t = now;
	if (!playing && !req && play_name[0]) {
		play_request(play_dir, play_name, 0, 0);
	} else if (playing && (!np_open || dark)) {
		np_open = 1;
		if (dark)
			light_up();
		else
			draw_screen();
	} else if (playing && np_paused) {
		key_inject = KEY_PLAY;
	}
}

/* The highlighted text scrolls when it does not fit. */
static void scroll_tick(void)
{
	int x, y, w, h;
	ui_scroll++;
	if (np_open) {
		if (!np_paused && g_width(&f_bold, np_title()) > LCD_W - 12)
			draw(126, 18);
	} else if (screen == S_HOME) {
		if (sel == H_NOW && g_width(&f_body, np_title()) > 81 && (playing || play_name[0]))
			draw_box(39, 85, 81, 16);
		else if (sel == H_BT && g_width(&f_body, bt_word()) > tiles[H_BT].w - 8)
			draw_box(tiles[H_BT].x, 63, tiles[H_BT].w, 16);
		if (sounding() && (ui_scroll & 1))
			draw_box(12, 91, 18, 20);
	} else if (grid_on()) {
		tile_box(sel, &x, &y, &w, &h);
		if (nent && g_width(&f_body, NAME(sel)) > w - 8)
			draw_box(x, y + h - (nent > 1 ? 16 : 24), w, 16);
	} else if (sel < list_count()) {
		char buf[64];
		struct item it;
		list_item(sel, &it, buf);
		if (g_width(&f_body, it.label) > label_w(&it))
			draw_box(8, ROW_Y0 + (sel - top) * ROW_H, 108, 21);
	}
}


/* The battery and the sleep timer: in the title line, and in the lists that have them too. */
static void draw_status(void)
{
	if (!np_open && (screen == S_SONG || screen == S_SETTINGS))
		draw_screen();
	else
		draw(0, HDR_H);
}

/* An empty battery cuts the power without notice. So a playing song's place is saved every five minutes, and
 * a battery that reads low for ten seconds on end is announced once. */
static void battery_tick(uint32_t now)
{
	static uint32_t t;
	static int low, shown = -1;
	if (now - t < 1000)
		return;
	t = now;
	if (live && now - save_t > 300000) {
		save_t = now;
		settings_save();
	}
	int l = battery_level() * 2 + usb_powered();
	if (l != shown) {
		shown = l;
		draw_status();
	}
	if (l > 3 || (l & 1)) {
		low = 0;
	} else if (low < 10 && ++low == 10) {
		save_all = 1;
		settings_save();
		light_up(); /* it is said only once */
		show_toast("Battery low");
	}
}

/* Counts the sleep timer down; the last 20 seconds fade the sound out. */
static void sleep_tick(void)
{
	uint32_t left = sleep_left(), mins = (left + 59999) / 60000;
	static uint32_t shown;
	int f = left >= 20000 ? 20 : (int)(left / 1000);
	if (!sleep_i)
		mins = 0;
	else if (!left) {
		sleep_i = 0;
		settings_save();
		power_sleep();
	}
	if (mins != shown) {
		shown = mins;
		ui_note[0] = 0;
		if (mins) {
			num_str(ui_note, mins);
			strcpy(ui_note + strlen(ui_note), "m");
		}
		draw_status();
	}
	if (sleep_i && f != fade) {
		if (fade == 20) /* also when reading a big folder has skipped a second */
			show_toast("Sleep: any key stops");
		fade = f;
		apply_volume();
	}
}

#ifdef SIM
static void sim_check(void)
{
	int n = screen == S_HOME ? NHOME : list_count();
	sim_must(sel >= 0 && (sel < n || !sel), "selection outside the list");
	sim_must(screen == S_HOME || (top >= 0 && top <= sel && sel < top + (grid_on() ? CSLOTS : ROWS)), "selection out of sight");
	sim_must(!grid_on() || !(top & 1), "tiles out of step");
	sim_must(playing || (!np_open && !live && !np_paused && screen != S_SONG && screen != S_OUT), "player screen without a song");
	sim_must(screen != S_DEV || dev < bt_ndev, "device menu without a device");
	sim_must(win_at >= 0 && win_at <= win_all, "place in the folder");
}
#endif

static void card_tick(uint32_t now);

/* sleep timer; messages; screen timeout; scrolling; pictures; Bluetooth. Draws what changed. */
static void ticks(void)
{
	static uint32_t dim_t, glide_t;
	tele_update();
	bt_tick();
	bt_list();
#ifdef SIM
	sim_check();
#endif
	uint32_t now = clock_ms(); /* not earlier: a message shown by bt_tick() would lie in the future */
	keys_seek = playing && np_open; /* there, holding Next / Prev winds */
	if (soak)
		soak_tick(now);
	sleep_tick();
	battery_tick(now);
	now = clock_ms();
	if ((vol_on && now - vol_t > 1500) || (toast[0] && now - toast_t > 2000)) {
		vol_on = 0;
		toast[0] = 0;
		draw(0, HDR_H);
	}
	if (jump_on && now - jump_t > 700) {
		jump_on = 0;
		draw(64, 32);
	}
	if (busy_bt())
		wake_t = now;
	if (dark)
		return;
	card_tick(now);
	if (dim_to < 0 && off_secs[scr_off] && now - wake_t > off_secs[scr_off] * 1000u)
		dim_to = backlight;
	if (dim_to >= 0) {
		if (now - dim_t < 40)
			return;
		dim_t = now;
		backlight_on((uint8_t)(dim_to = dim_to > 0 ? dim_to - 1 : 0));
		if (!dim_to) {
			dim_to = -1;
			dark = 1;
		}
		return;
	}
	if (glide && now - glide_t >= 10) { /* the highlight slides over */
		glide_t = now;
		glide /= 2;
		draw(ROW_Y0 + (sel - top - 1) * ROW_H, 3 * ROW_H);
	}
	if (now - scroll_t > 45) {
		scroll_t = now;
		scroll_tick();
	}
#ifdef SIM
	int wall_was = have_wall;
	if (!glide)
		sim_settled(draw_screen, np_open);
	if (wall_was != have_wall) /* the check was the first to miss the card */
		draw_screen();
#endif
	if (grid_on() && !np_open) {
		int x, y, w, h, i = cover_step();
		if (i >= 0) {
			tile_box(i, &x, &y, &w, &h);
			draw_box(x, y, w, h);
		}
	}
}

/* 1 = this press only woke the screen */
static int wake(int k)
{
	int cancel = 0;
	if (k == KEY_NONE)
		return 0;
	hand_t = clock_ms();
	tele.last_key = (uint32_t)k;
	tele.keys++;
	if (fade < 20) { /* any key stops the sleep timer in its last seconds */
		sleep_i = 0;
		fade = 20;
		apply_volume();
		show_toast("Staying awake");
		cancel = 1;
	}
	int was = dark;
	light_up();
	if (!was)
		return cancel;
	/* volume and the power menu always work, the player's keys on its own screen */
	return cancel || (k != KEY_VOLUP && k != KEY_VOLDN && k != KEY_POWER && !(np_open && (k == KEY_PLAY || k == KEY_NEXT || k == KEY_PREV || k >= KEY_FWD)));
}

void recapp_background(void)
{
	tele_update();
	bt_poll();
}

/* the card may have been pulled since it was last used */
static int card_there(void)
{
	FRESULT fr = mounted ? f_stat(play_dir[0] ? play_dir : "/Music", &fno) : FR_OK;
	if (fr == FR_DISK_ERR || fr == FR_NOT_READY)
		mounted = 0;
	return mounted;
}

/* ---------- playing ---------- */

static char req_dir[256], req_name[256];
static uint32_t req_pos, req_secs;

static void play_request(const char *d, const char *name, uint32_t pos, uint32_t secs)
{
	strcpy(req_dir, d);
	strcpy(req_name, name);
	req_pos = pos;
	req_secs = secs;
	req = 1;
	stop_req = playing;
	guard_user_play(); /* an explicit Play: may use the speaker when nothing is plugged in */
}

static void np_start(uint32_t hz, uint32_t ch, uint32_t kbps)
{
	(void)hz;
	(void)ch;
	(void)kbps;
	np_paused = 0;
	memset(np_bar, 0, sizeof(np_bar));
	np_sec = -1;
	ui_scroll = 0;
	live = 1; /* first: Home shows it */
	draw_screen();
	if (!vol) /* the reason why nothing is heard */
		show_volume();
}

static void np_progress(uint32_t pos, uint32_t total)
{
	np_fill = player_total_secs ? (int)(player_secs * (LCD_W - 16) / player_total_secs) : total ? (int)((uint64_t)pos * (LCD_W - 16) / total) : 0;
	np_fill = np_fill > LCD_W - 16 ? LCD_W - 16 : np_fill;
	ticks();
	if ((int)player_secs != np_sec) {
		np_sec = (int)player_secs;
		if (np_open)
			draw(144, 16);
	}
}

static void np_levels(const uint8_t *lv, int n)
{
	static int row = VIZ_END;
	static uint32_t budget = 5;
	uint32_t t0 = cycles();
	int slices = 0;
	for (int i = 0; i < n && i < NBANDS; i++) {
		int h = lv[i];
		np_bar[i] = h > np_bar[i] - 20 ? h : np_bar[i] - 20;
	}
	/* Spare time per piece of sound decides how much is drawn; 5 ms always stay free. */
	if (audio_idle < 5 * CYCLES_PER_MS)
		budget = budget > 3 ? budget - 2 : 1;
	else if (audio_idle > 8 * CYCLES_PER_MS && budget < 16)
		budget++;
	if (!np_open || dark)
		return;
	do {
		if (row >= VIZ_END) {
			row = VIZ_TOP;
			viz_begin();
			tele.pictures++;
		}
		int h = VIZ_END - row > STRIP_H ? STRIP_H : VIZ_END - row;
		gfx_paint(scene, row, h);
		row += h;
	} while (++slices < 6 && cycles() - t0 < budget * CYCLES_PER_MS); /* one picture at most */
}

static void np_pause(int paused)
{
	np_paused = paused;
	draw_screen();
	bt_resume = paused && guard_lost();
	if (paused)
		settings_save();
	if (bt_resume && bt_away && !bt_retry && bt_state != BT_CONNECTING && np_open)
		over_open(S_OUT);
}

/* This board has volume buttons (their pins rest high): M is free for the song's options. */
static int have_vol(void) { return keys_have_vol || (REG(0xc01c0234) >> 23 & 3) == 3; }

static void np_key(int k) { volume_step(k == KEY_MENU || k == KEY_VOLUP ? 1 : -1); }

/* Every poll of the running player: its own screen lets the player have the keys, any other screen
 * is worked by the normal interface while the music goes on. */
static int np_wake(int k)
{
	int from_headset = remote && k == remote;
	if (k != KEY_NONE)
		remote = 0;
	if (stop_req)
		return 2;
	if (k == KEY_NONE || from_headset) /* straight to the player, and a dark screen stays dark */
		return 0;
	if (wake(k))
		return 1;
	if (k == KEY_POWER) { /* the player opens the menu: save first, as it may switch off */
		settings_save();
		return 0;
	}
	if (np_open) {
		if (k == KEY_MENU && have_vol()) {
			over_open(S_SONG);
			return 1;
		}
		if (k != KEY_BACK)
			return k == KEY_PLAY && np_paused && bt_away && guard_jack() != JACK_PHONES ? over_open(S_OUT), 1 : 0;
		np_open = 0;
		ui_scroll = 0;
		if (screen == S_MUSIC && !strcmp(cwd, play_dir))
			land(K_SONG, play_name); /* the player may have moved on since */
		draw_screen();
		return 1;
	}
	ui_key(k);
	return stop_req ? 2 : 1;
}

static struct player_ui np_ui = { np_start, np_progress, np_pause, np_key, np_levels, ticks, np_wake };

static void run_player(void)
{
	static char path[520];
	int bad = 0, known = 0;
	playing = np_open = 1;
	for (;;) {
		if (req) {
			strcpy(play_dir, req_dir);
			strcpy(play_name, req_name);
			player_resume_pos = req_pos;
			player_resume_secs = req_secs;
			play_pos = req_pos;
			play_secs = req_secs;
			req = stop_req = 0;
			round_now.n = 0;
			np_open = 1;
		}
		if (clock_ms() - save_t > 10000) { /* a sudden power loss comes back to this song; not for quick skips */
			save_t = clock_ms();
			settings_save();
		}
		if (!known)
			pick(PICK_NONE, 0);
		known = 0;
		path_join(path, play_dir, play_name);
		pretty_name(np_name, sizeof(np_name), play_name);
		np_fill = 0;
		uint32_t errors = sd_errors;
		int r = player_play(path, &np_ui);
		if (r == PLAYER_ERROR && !live && sd_errors != errors) /* the card failed before the song began */
			r = player_play(path, &np_ui);
		live = np_paused = 0;
		player_resume_pos = player_resume_secs = 0;
		if (stop_req) {
			stop_req = 0;
			play_pos = player_pos;
			play_secs = player_secs;
			if (req)
				continue;
			break;
		}
		play_pos = play_secs = 0;
		if (r == PLAYER_ERROR) { /* unreadable: say so and move on, but never loop forever */
			show_toast(card_there() ? "Can't play file" : "Card removed");
			ticks();
			int k = keys_poll(); /* any key ends a row of unreadable files */
			wake(k);
			if (++bad > np_total || k != KEY_NONE)
				break;
		} else {
			bad = 0;
		}
		if (r == PLAYER_DONE && repeat == REPEAT_ONE)
			continue;
		if (r == PLAYER_PREV && player_secs > 3) /* first press restarts the song, second goes back */
			continue;
		int at = np_idx, mixed = shuffle, wrap = repeat == REPEAT_ALL || soak || r == PLAYER_NEXT;
		int ok = r == PLAYER_PREV ? pick(mixed ? PICK_UNSHUFFLE : PICK_PREV, 1) : pick(mixed ? PICK_SHUFFLE : PICK_NEXT, wrap);
		if (!ok) {
			if (r == PLAYER_ERROR && !mounted) { /* the card was pulled out: go on from here when it is back */
				play_pos = player_pos;
				play_secs = player_secs;
			}
			break;
		}
		if (!mixed && np_total) { /* the number is known without reading the folder again */
			np_idx = (at + (r == PLAYER_PREV ? np_total - 1 : 1)) % np_total;
			known = 1;
		}
	}
	if (screen == S_OUT)
		over_close();
	playing = np_open = live = np_paused = bt_resume = 0;
	if (bt_away && !bt_retry && bt_state != BT_CONNECTING && screen != S_BT)
		bt_stop();
	guard_off();
	settings_save();
	if (screen == S_SONG)
		over_close();
	else
		draw_screen();
}

/* ---------- navigation ---------- */

/* scrolls just far enough to have the selected entry in sight */
static void follow(void)
{
	if (grid_on()) {
		if (sel < top || sel >= top + CSLOTS)
			top = sel < top ? sel / 2 * 2 : sel / 2 * 2 - 2;
	} else if (sel < top) {
		top = sel;
	} else if (sel >= top + ROWS) {
		top = sel - ROWS + 1;
	}
}

static void go(int s, int row)
{
	screen = s;
	sel = row;
	top = ui_scroll = 0;
	if (s != S_HOME)
		follow();
	draw_screen();
}

static void go_home(void) { go(S_HOME, home_sel); }

/* highlights a name of the folder on show */
static int land(int kind, const char *name)
{
	for (int i = 0; i < nent; i++)
		if (KIND(i) == kind && (kind > K_SONG || !strcmp(NAME(i), name))) {
			sel = i;
			follow();
			return 1;
		}
	return 0;
}

/* reads cwd and highlights a name in it, wherever in the folder it is */
static void load_at(int kind, const char *name)
{
	scratch[0] = (char)kind;
	strcpy(scratch + 1, name);
	load_dir();
	if (!land(kind, scratch + 1) && nent < win_all)
		load_window(scratch, 0);
}

/* opens cwd; in the folder of the current song on that song */
static void show_dir(void)
{
	if (!strcmp(cwd, play_dir) && play_name[0] && !(at_top() && !loose))
		load_at(K_SONG, play_name);
	else
		load_dir();
	draw_screen();
}

static void to_top(void)
{
	loose = 0;
	strcpy(cwd, mounted && f_stat("/Music", &fno) == FR_OK ? "/Music" : "/");
	load_dir();
}

/* the folder of the current song, of many, is where to look first; a song outside folders has none */
static void land_playing(void)
{
	size_t n = strlen(cwd);
	if (!memcmp(play_dir, cwd, n) && play_dir[n - (n == 1)] == '/') {
		strcpy(name_a, play_dir + n + (n > 1));
		char *end = strchr(name_a, '/');
		if (end)
			*end = 0;
		load_at(K_DIR, name_a);
	}
}

static void open_music(void)
{
	screen = S_MUSIC;
	ui_scroll = 0;
	if (!mounted && !playing)
		try_mount();
	to_top();
	if (!nent && !playing) { /* card pulled or swapped since the last mount */
		try_mount();
		to_top();
	}
	land_playing();
	draw_screen();
}

/* A card went in or out: use it, or the built-in storage, without being asked. A song that plays finds
 * out by itself. */
static HICODE void card_tick(uint32_t now)
{
	static uint32_t t;
	static int useless; /* the card there is cannot be read */
	int on = mounted && !disk_builtin();
	if (now - t < 1500 || req || screen == S_REC || (playing && (!np_paused || !on)))
		return;
	t = now;
	int c = disk_card();
	if (c == on || (c && useless)) {
		useless &= c;
		return;
	}
	if (playing) {
		stop_req = 1;
		return;
	}
	try_mount();
	useless = c && (!mounted || disk_builtin());
	if (useless)
		return;
	if (screen == S_MUSIC)
		to_top();
	draw_screen();
	show_toast(c ? "Card ready" : mounted ? "Built-in storage" : "Card removed");
}

static void go_parent(void)
{
	if (!strcmp(cwd, REC_DIR)) {
		to_top();
		land(K_REC, 0);
		draw_screen();
		return;
	}
	char *p = strrchr_last_slash(cwd), *to = name_a;
	strcpy(to, p + 1);
	p[p == cwd] = 0;
	load_at(K_DIR, to);
	draw_screen();
}

static void back(void);
static void open_bt(void)
{
	bt_auto_scan = bt_state != BT_CONNECTED;
	if (bt_state == BT_OFF || bt_state == BT_ERROR)
		bt_power(1);
	go(S_BT, bt_cur >= 0 ? 1 + bt_cur : known_row());
	bt_auto_sel = !sel;
}

static void do_power(void)
{
	settings_save();
	powermenu();
	if (screen == S_REC)
		recapp_redraw();
	else
		draw_screen();
}

static void activate(void)
{
	struct item it;
	ui_scroll = jump_on = 0;
	switch (screen) {
	case S_HOME:
		home_sel = sel;
		switch (sel) {
		case H_MUSIC: open_music(); break;
		case H_BT: open_bt(); break;
		case H_NOW:
			if (playing) {
				np_open = 1;
				draw_screen();
			} else if (play_name[0] && (card_there() || try_mount())) {
				play_request(play_dir, play_name, play_pos, play_secs);
			} else {
				open_music();
			}
			break;
		case H_REC:
			if (disk_builtin() || (!playing && !card_there() && !try_mount())) {
				draw_screen(); /* it has just been found missing */
				show_toast("Insert a card");
				break;
			}
			open_rec = 1;
			cut_song = playing;
			stop_req = playing;
			break;
		case H_STYLE: go(S_STYLE, theme_idx); break;
		case H_SETTINGS: go(S_SETTINGS, 0); break;
		default: key_inject = KEY_POWER;
		}
		break;
	case S_MUSIC:
		if (!nent) {
			if (!playing)
				open_music();
		} else if (KIND(sel) == K_LOOSE) {
			loose = 1;
			show_dir();
		} else if (KIND(sel) == K_REC) {
			strcpy(cwd, REC_DIR);
			show_dir();
		} else if (ISDIR(sel)) {
			if (strlen(cwd) + strlen(NAME(sel)) + 2 > sizeof(cwd)) {
				show_toast("Folder too deep");
				break;
			}
			path_join(scratch, cwd, NAME(sel));
			strcpy(cwd, scratch);
			show_dir();
		} else if (playing && !strcmp(NAME(sel), play_name) && !strcmp(cwd, play_dir)) {
			np_open = 1;
			draw_screen();
		} else {
			play_request(cwd, NAME(sel), 0, 0);
		}
		break;
	case S_BT:
		if (sel == 0) {
			bt_failed = 0;
			bt_auto_scan = bt_auto_sel = bt_state == BT_OFF || bt_state == BT_ERROR;
			bt_power(bt_auto_scan);
			draw_screen();
		} else if (sel > bt_ndev) {
			bt_failed = bt_auto_scan = 0;
			bt_scan();
			bt_auto_sel = 2;
		} else if (sel - 1 == bt_cur && bt_state == BT_CONNECTED) {
			dev = sel - 1;
			go(S_DEV, 0);
		} else {
			bt_failed = 0;
			bt_connect(sel - 1);
		}
		break;
	case S_OUT:
		if (sel) {
			bt_stop();
			remote_next = KEY_PLAY;
		} else {
			if (!bt_retry)
				bt_reconnect();
			bt_resume = 1;
		}
		over_close();
		break;
	case S_DEV:
		if (sel) {
			forgot = dev == bt_cur && bt_state == BT_CONNECTED;
			bt_auto_scan = 2;
			bt_forget(dev);
			show_toast("Forgotten");
		}
		else if (dev == bt_cur && bt_state == BT_CONNECTED)
			bt_disconnect();
		else
			bt_connect(dev);
		go(S_BT, dev + 1 < list_count() ? dev + 1 : 0);
		break;
	case S_STYLE:
		ui_set_theme(sel);
		draw_screen();
		break;
	case S_ASK:
		if (!sel) {
			back();
			break;
		}
		settings_save();
		power_leave(ask_usb);
		break;
	case S_SONG:
		if (sel == 3) { /* its folder, highlighted */
			strcpy(cwd, play_dir);
			loose = at_top();
			screen = S_MUSIC;
			show_dir();
			break;
		}
		__attribute__((fallthrough)); /* the first three settings */
	case S_SETTINGS:
		switch (sel) {
		case 0:
			shuffle = !shuffle;
			round_now.n = 0;
			draw_screen();
			show_toast(shuffle ? "Shuffle on" : "Shuffle off");
			return;
		case 1:
			repeat = (repeat + 1) % NREPEAT;
			draw_screen();
			show_toast(repeat == REPEAT_ALL ? "Repeat all" : repeat ? "Repeat one" : "Repeat off");
			return;
		case 2:
			sleep_i = (sleep_i + 1) % 4;
			sleep_t = clock_ms();
			strcpy(scratch, "Off in ");
			list_item(2, &it, scratch + 7); /* "15 min" */
			draw_screen();
			show_toast(sleep_i ? scratch : "Sleep timer off");
			return;
		case 3:
			backlight = backlight >= 10 ? 2 : backlight + 1;
			backlight_on((uint8_t)backlight);
			break;
		case 4: scr_off = (scr_off + 1) % NSCROFF; break;
		case 5: jack_guard = !jack_guard; break;
		case 6: bt_auto = !bt_auto; break;
		case 12: chime_off = !chime_off; break;
		case 8:
			show_toast(!playing && !try_mount() ? "No card found" : disk_builtin() ? "Built-in storage" : "Card ready");
			break;
		case 10:
		case 11:
			ask_usb = sel == 11;
			go(S_ASK, 0);
			return;
		}
		draw_screen();
		break;
	}
}

static void back(void)
{
	ui_scroll = jump_on = 0;
	if (screen == S_HOME) {
		if (playing) {
			np_open = 1;
			draw_screen();
		}
	} else if (screen == S_SONG) {
		settings_save();
		over_close();
	} else if (screen == S_ASK) {
		go(S_SETTINGS, 10 + ask_usb);
	} else if (screen == S_MUSIC && loose) {
		to_top();
		land(K_LOOSE, 0);
		draw_screen();
	} else if (screen == S_MUSIC && !at_top()) {
		go_parent();
	} else if (screen == S_DEV) {
		go(S_BT, dev + 1);
	} else if (screen == S_OUT) {
		over_close();
	} else {
		if (screen == S_BT && bt_away == BTA_MOVED && !bt_retry && bt_state != BT_CONNECTING)
			bt_reconnect(); /* searched and chose nothing: back to the ones from before */
		settings_save();
		go_home();
	}
}

/* M or Down held for 1.5 s: larger steps */
static int fast(int k)
{
	static uint32_t last;
	static int key, n;
	uint32_t now = clock_ms();
	n = k == key && now - last < 160 ? n + 1 : 0;
	key = k;
	last = now;
	return n > 12;
}

/* one key press on any screen except the player's own and the recorder */
static void ui_key(int k)
{
	bt_list();
	int n, old = sel, was = top, quick = fast(k), d = k == KEY_MENU ? -1 : 1, sliding = glide;
	bt_auto_sel = 0; /* the user is choosing now */
	switch (k) {
	case KEY_VOLUP: volume_step(1); return;
	case KEY_VOLDN: volume_step(-1); return;
	case KEY_PLAY: activate(); return;
	case KEY_BACK: back(); return;
	case KEY_POWER:
	case KEY_FWD:
	case KEY_RWD: return;
	}
	if (screen == S_HOME) {
		home_key(k);
		if (sel == old)
			return;
		ui_scroll = 0;
		draw(tiles[old].y, old < H_REC ? tiles[old].h : 39);
		draw(tiles[sel].y, sel < H_REC ? tiles[sel].h : 39);
		return;
	}
	if (grid_on()) {
		int rows = (nent + 1) / 2;
		if (k == KEY_NEXT && nent == 1) {
			activate();
			return;
		}
		if (k == KEY_PREV && !sel && !win_at) {
			back();
			return;
		}
		if (k == KEY_NEXT)
			sel++;
		else if (k == KEY_PREV)
			sel--;
		else
			sel += 2 * d;
		if (k == KEY_DOWN && sel >= nent && old / 2 < rows - 1)
			sel = nent - 1; /* the last row is half full */
		if (sel < 0 || sel >= nent) {
			if (window_step(sel < 0 ? -1 : 1))
				old = -1;
			else if (k == KEY_NEXT)
				sel = 0;
			else
				sel = k == KEY_DOWN ? old & 1 && nent > 1 : (rows - 1) * 2 + (old & 1) < nent ? (rows - 1) * 2 + (old & 1) : nent - 1;
		}
	} else {
		n = list_count();
		if (k == KEY_NEXT) {
			if (screen == S_BT && sel > 0 && sel <= bt_ndev && !busy_bt()) { /* right: options of this device */
				dev = sel - 1;
				go(S_DEV, 0);
			} else if (screen != S_BT || sel) { /* right on the switch would turn it off */
				activate();
			}
			return;
		}
		if (k == KEY_PREV) {
			back();
			return;
		}
		if (!n)
			return;
		if (quick && n > 2 * ROWS) {
			sel += 6 * d;
			if (d < 0 ? sel < 0 && old : sel >= n && old < n - 1)
				sel = d < 0 ? 0 : n - 1; /* stop at the end before going around */
			jump_on = 1;
			jump_t = clock_ms();
			old = -1;
		} else {
			sel += d;
		}
		if (sel < 0 || sel >= n) {
			if (screen == S_MUSIC && window_step(d))
				old = -1;
			else
				sel = d < 0 ? n - 1 : 0;
		}
	}
	follow();
	if (sel == old)
		return;
	ui_scroll = 0;
	if (old >= 0 && top == was && !grid_on() && (sel - old == 1 || old - sel == 1)) {
		glide = (sel - old) * 15;
		int first = (sel > old ? old - !!sliding : sel) - top; /* still sliding: also in the row before */
		draw(ROW_Y0 + first * ROW_H, (2 + !!sliding) * ROW_H);
	} else {
		draw_screen();
	}
}

/* ---------- boot ---------- */

static int boot_k;
static FIL boot_img;

static void scene_boot(void)
{
	uint16_t c = g_mix(T->bg, T->text, boot_k > 16 ? 16 : boot_k);
	g_grad(T->bg, T->bg2);
	g_icon(&logo, 64 - logo.w / 2, 66 - logo.h / 2, g_mix(T->bg, T->accent, boot_k > 16 ? 16 : boot_k));
	g_text(&f_bold, 64 - g_width(&f_bold, os_name) / 2, 104, os_name, c);
	g_rrect(34, 136, 60, 4, 2, T->surface);
	g_rrect(34, 136, 60 * boot_k / 32, 4, 2, T->accent);
}

static void scene_boot_art(void) { art_strip(0); }
static void scene_boot_img(void) { bmp_strip(&boot_img); }

static void boot_anim(int to)
{
	for (; boot_k < to; boot_k++) {
		gfx_paint(scene_boot, 30, 115);
		delay(6);
	}
}

/* The player's own sounds: bells, one after the other, each a decaying oscillator. The startup one goes
 * on while Home is already there, a piece per call; ends at once when there is something else to hear. */
int chime_n = -1, chime_which; /* < 0: over; the simulator allows the speaker until then */
static float ring[8][2];

void chime_start(int which)
{
	if (chime_off || !vol)
		return;
	memset(ring, 0, sizeof(ring));
	chime_which = which;
	guard_user_play();
	audio_volume(0xa8);
	chime_n = 0;
	audio_start(16000);
}

int chime(void)
{
	static const float bell[8][2] = { { 1.98621154f, 1139.36f }, { 1.94654436f, 3395.44f }, { 1.88128370f, 4472.22f }, { 1.83301023f, 5054.53f }, { 1.70611377f, 5737.22f }, { 1.54063517f, 5610.43f }, { 1.01983766f, 4731.73f }, { 1.01674274f, 3789.41f } };
	static const struct { uint8_t pieces, step, bells[8]; } tunes[] = { /* 8: a rest */
		{ 44, 3, { 0, 1, 2, 3, 4, 5, 6, 7 } }, { 28, 3, { 5, 3, 1, 8, 8, 8, 8, 8 } }, { 38, 2, { 3, 3, 8, 4, 5, 6, 8, 8 } } };
	float (*y)[2] = ring;
	unsigned at = (unsigned)chime_n / tunes[chime_which].step;
	if (chime_n < 0)
		return 0;
	if (chime_n == tunes[chime_which].pieces || req || open_rec) {
		audio_drop();
		guard_off();
		apply_volume();
		chime_n = -1;
		return 0;
	}
	int16_t *p = (int16_t *)(shared_buf + chime_n % 6 * 3072), *q = p;
	if (chime_n % tunes[chime_which].step == 0 && at < 8 && tunes[chime_which].bells[at] < 8)
		y[tunes[chime_which].bells[at]][0] = bell[tunes[chime_which].bells[at]][1];
	for (int i = 0; i < 768; i++) {
		float s = 0;
		for (int b = 0; b < 8; b++) {
			float n = bell[b][0] * y[b][0] - 0.99949221f * y[b][1];
			y[b][1] = y[b][0];
			y[b][0] = n;
			s += n;
		}
		*q++ = (int16_t)s;
		*q++ = (int16_t)s;
	}
	for (int i = 0; i < ROUTE_CONFIRM; i++) { /* a single odd sample must not mute the speaker for long */
		guard_poll();
		delay(1);
	}
	audio_queue(p, 3072);
	return ++chime_n;
}

void *main(void)
{
	wdt_arm();
#ifndef SIM
	crash_init(tele.crash);
#endif
	/* On the first start after an installation the boot program has just renewed its second copy of the
	 * system, and left a table changed: the built-in storage is usable only after another start. */
	nand_state = nand_init();
	if (nand_state >= NAND_CHANGED && LAST->how != UPDATED) {
		REC->how = UPDATED;
		power_restart();
	}
	/* DMA block out of reset + clock on (SD, audio, mic) */
	CMU_DEVCLKEN |= 1;
	RMU_CTL |= 1;
	cpu_clock_mhz(96);
	backlight_on(0); /* still on from the startup logo; the display is white while it starts */
	lcd_init();
	gfx_init();
	ui_set_theme(0);
	have_boot_art = art_ok(&art_boot, sizeof(art_boot));
	have_wall_art = art_ok(&art_wall, sizeof(art_wall));
	gfx_paint(have_boot_art ? scene_boot_art : scene_boot, 0, LCD_H);
	uint32_t shown = clock_ms();
	if (have_boot_art) {
		for (int b = 1; b < backlight; b++) { /* fade in */
			backlight_on((uint8_t)b);
			delay(45);
		}
	}
	backlight_on((uint8_t)backlight);
	if (!have_boot_art)
		boot_anim(18);
	keys_init();
	guard_init(); /* speaker gate closed before the DAC/PA power-up */
	audio_init();
	if (try_mount()) {
		if (play_name[0])
			home_sel = H_NOW; /* Play goes on where it stopped */
	}
	apply_volume();
	chime_start(LAST->how == UPDATED ? SND_INSTALLED : SND_START);
	int own = mounted && bmp_open(&boot_img, "/Style/boot.bmp", LCD_W, LCD_H);
	if (own) {
		gfx_paint(scene_boot_img, 0, LCD_H);
		f_close(&boot_img);
	}
	if (own || have_boot_art) {
		while (clock_ms() - shown < 2200)
			if (!chime())
				delay(5);
	} else {
		boot_anim(33);
	}
	backlight_on((uint8_t)backlight);
	if (bt_auto)
		bt_power(1);
	wake_t = clock_ms();
	go_home();

	uint32_t rec_t = 0;
	for (;;) {
		wdt_feed();
		chime();
		if (req) {
			run_player();
			continue;
		}
		if (open_rec) {
			open_rec = 0;
			screen = S_REC;
			rec_t = clock_ms();
			guard_free = 1; /* recordings are played back here without the choice of the music screen */
			recapp_open(cut_song);
		}
		int k = keys_poll();
		if (screen == S_REC) { /* the recorder animates on its own, keys or not */
			tele_update();
			bt_poll();
			bt_key(); /* a headset key means nothing here, and must not start the music later */
			wake_t = clock_ms();
			if (k == KEY_POWER)
				do_power();
			else if (k == KEY_VOLUP || k == KEY_VOLDN)
				;
			else if (k != KEY_NONE && !recapp_key(k)) {
				guard_free = 0;
				sleep_t += clock_ms() - rec_t; /* the sleep timer stood still, as the title line showed */
				if (cut_song)
					home_sel = H_NOW;
				go_home();
				if (cut_song)
					show_toast("Continue your song?");
				cut_song = 0;
			} else {
				recapp_pump();
				if (k == KEY_NONE)
					delay(1);
			}
			continue;
		}
		if (k != KEY_NONE && remote) /* the music ended before the headset key reached it */
			remote = k = KEY_NONE;
		ticks();
		if (k == KEY_NONE)
			delay(1);
		else if (!wake(k)) {
			if (k == KEY_POWER)
				do_power();
			else
				ui_key(k);
		}
	}
}
