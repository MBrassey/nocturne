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

enum { S_HOME, S_MUSIC, S_BT, S_DEV, S_REC, S_STYLE, S_SETTINGS, S_OUT };
enum { H_MUSIC, H_BT, H_NOW, H_REC, H_STYLE, H_SETTINGS, H_POWER, NHOME };
enum { M_ORDER, M_REPEAT, M_ONE, M_SHUFFLE, NMODES };
#define NSCROFF 4
#define VOLMAX 30

void disk_forget(void);

static FATFS fs;
static int mounted;
static char cwd[256] = "/";
static int nent, sel, top, screen = S_HOME, home_sel, truncated, dev;
static int vol = 12, wired_vol = 12, backlight = 7, mode, scr_off = 2, bt_auto;
static int playing;  /* a track is loaded (it may be paused) */
static int np_open;  /* ..and its screen is showing */
static int dark;     /* screen switched off by the timer */
static int soak;     /* endurance test, started over USB */

static void draw_screen(void);
static void ui_key(int k);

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

static void apply_volume(void)
{
	if (bt_state == BT_CONNECTED && bt_abs) {
		audio_volume(0xbe);
		bt_set_volume(vol * 127 / VOLMAX);
	} else {
		audio_volume(vol ? (uint32_t)(0x40 + vol * (0xff - 0x40) / VOLMAX) : 0);
	}
}

/* ---------- saved settings: /A02OS.CFG on the card ---------- */

#define CFG_PATH "/A02OS.CFG"
#define CFG_MAGIC 0x41303243u /* "C20A" */
#define CFG_VER 4
struct cfg {
	uint32_t magic;
	uint8_t version, theme, vol, backlight, jack_guard, mode, scr_off, bt_auto, bt_last[6], turn, pad;
	uint32_t pos, secs; /* where the last track stopped */
	char dir[256], name[256];
	uint32_t sum;
};
static struct cfg cfg_saved, cfg_now;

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
	c->mode = (uint8_t)mode;
	c->scr_off = (uint8_t)scr_off;
	c->bt_auto = (uint8_t)bt_auto;
	memcpy(c->bt_last, bt_last, 6);
	c->pos = play_pos;
	c->secs = play_secs;
	strcpy(c->dir, play_dir);
	strcpy(c->name, play_name);
	c->turn = cfg_saved.turn;
	c->sum = cfg_sum(c);
}

/* The file holds two copies, written in turn: losing power while writing one leaves the other. */
#define CFG_SLOT 1024u

static int cfg_read(FIL *f, struct cfg *c, uint32_t slot)
{
	UINT br;
	return f_lseek(f, slot * CFG_SLOT) == FR_OK && f_read(f, c, sizeof(*c), &br) == FR_OK && br == sizeof(*c) &&
		c->magic == CFG_MAGIC && c->version == CFG_VER && c->sum == cfg_sum(c);
}

/* Missing, short or corrupt file: keep the defaults. Values are range-checked. */
static void settings_load(void)
{
	FIL f;
	struct cfg *c = &cfg_now;
	if (f_open(&f, CFG_PATH, FA_READ) != FR_OK)
		return;
	int a = cfg_read(&f, &cfg_now, 0), b = cfg_read(&f, &cfg_saved, 1);
	f_close(&f);
	if (!a && !b) {
		cfg_saved.magic = 0;
		return;
	}
	if (b && (!a || (int8_t)(cfg_saved.turn - cfg_now.turn) > 0))
		cfg_now = cfg_saved;
	if (c->theme < ui_nthemes())
		ui_set_theme(c->theme);
	if (c->vol <= VOLMAX)
		vol = wired_vol = c->vol;
	if (c->backlight >= 2 && c->backlight <= 10)
		backlight = c->backlight;
	jack_guard = c->jack_guard != 0;
	if (c->mode < NMODES)
		mode = c->mode;
	if (c->scr_off < NSCROFF)
		scr_off = c->scr_off;
	bt_auto = c->bt_auto != 0;
	memcpy(bt_last, c->bt_last, 6);
	c->dir[255] = c->name[255] = 0;
	if (!playing) {
		strcpy(play_dir, c->dir);
		strcpy(play_name, c->name);
		play_pos = c->pos;
		play_secs = c->secs;
	}
	cfg_saved = *c;
}

/* Writes only when something changed since the last load/save. */
static uint32_t save_t;
static void settings_save(void)
{
	FIL f;
	UINT bw;
	if (playing) {
		play_pos = player_pos;
		play_secs = player_secs;
	}
	cfg_current(&cfg_now);
	if (!mounted || !memcmp(&cfg_now, &cfg_saved, sizeof(cfg_now)))
		return;
	cfg_now.turn++;
	cfg_now.sum = cfg_sum(&cfg_now);
	if (f_open(&f, CFG_PATH, FA_WRITE | FA_OPEN_ALWAYS) != FR_OK)
		return;
	FRESULT fr = f_lseek(&f, (cfg_now.turn & 1) * CFG_SLOT);
	if (fr == FR_OK)
		fr = f_write(&f, &cfg_now, sizeof(cfg_now), &bw);
	if (f_close(&f) == FR_OK && fr == FR_OK && bw == sizeof(cfg_now))
		cfg_saved = cfg_now;
}

/* ---------- names and folders ---------- */

static int up(int c) { return c >= 'a' && c <= 'z' ? c - 32 : c & 0xff; }

/* case-insensitive, numbers in numeric order (2 before 10) */
static int name_cmp(const char *x, const char *y)
{
	for (;; x++, y++) {
		if (*x >= '0' && *x <= '9' && *y >= '0' && *y <= '9') {
			uint32_t m = 0, n = 0;
			while (*x >= '0' && *x <= '9')
				m = m * 10 + (uint32_t)(*x++ - '0');
			while (*y >= '0' && *y <= '9')
				n = n * 10 + (uint32_t)(*y++ - '0');
			if (m != n)
				return m < n ? -1 : 1;
		}
		int d = up(*x) - up(*y);
		if (d || !*x)
			return d;
	}
}

/* Listing for browsing: names packed in a pool, sorted index. */
#define MAXENT 512
#define POOL 9000
static char pool[POOL];
static uint16_t ent[MAXENT]; /* pool offset; the first byte there is 'd' (folder), 'f' (song) or 'l' (loose songs) */
static int grid, loose; /* showing folder tiles; showing the songs that lie outside any folder */
#define ISDIR(i) (pool[ent[i]] == 'd')
#define NAME(i) (&pool[ent[i] + 1])

static DIR dir;
static FILINFO fno;

/* next folder or playable file; 0 = end. The card is busy for long stretches in big folders, so
 * the sound is stopped cleanly instead of running out. */
static int next_entry(int *n)
{
	while (f_readdir(&dir, &fno) == FR_OK && fno.fname[0]) {
		wdt_feed();
		if (playing && ++*n == 60)
			player_gap();
		if (fno.fname[0] == '.' || (fno.fattrib & (AM_HID | AM_SYS)))
			continue;
		if ((fno.fattrib & AM_DIR) || player_supported(fno.fname))
			return 1;
	}
	return 0;
}

static void covers_forget(void);
static int at_top(void) { return !strcmp(cwd, "/Music") || !strcmp(cwd, "/"); }

/* The top level shows folders only; songs lying beside them get a tile of their own. */
static void load_dir(void)
{
	uint32_t used = 0;
	int seen = 0, files = 0, first = at_top() && !loose;
	grid = 0;
	nent = sel = top = truncated = 0;
	if (!mounted || f_opendir(&dir, cwd) != FR_OK)
		return;
	while (next_entry(&seen)) {
		uint32_t n = strlen(fno.fname) + 2;
		if (fno.fattrib & AM_DIR) {
			if (loose || (first && !strcmp(cwd, "/") && !name_cmp(fno.fname, "Style")))
				continue;
		} else {
			files++;
			if (first)
				continue;
		}
		if (nent == MAXENT || used + n > POOL - 16) {
			truncated = 1;
			break;
		}
		pool[used] = (fno.fattrib & AM_DIR) ? 'd' : 'f';
		memcpy(&pool[used + 1], fno.fname, n - 1);
		int j = nent++;
		for (; j > 0; j--) { /* folders first */
			const char *a = &pool[used], *b = &pool[ent[j - 1]];
			if ((*a != *b ? *a - *b : name_cmp(a + 1, b + 1)) >= 0)
				break;
			ent[j] = ent[j - 1];
		}
		ent[j] = (uint16_t)used;
		used += n;
	}
	f_closedir(&dir);
	if (first && files && nent < MAXENT) {
		strcpy(&pool[used], nent ? "lOther songs" : "lAll songs");
		ent[nent++] = (uint16_t)used;
	}
	grid = nent && (first || !files);
	covers_forget();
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

/* The shuffled order counts the songs as the folder lists them: read it again up to the chosen one. */
static int pick_shuffled(int cur, int step)
{
	static uint32_t seed;
	int seen = 0, n = 0, want;
	seed = seed ? seed : rnd();
	want = (int)shuffle_step(seed, (uint32_t)np_total, (uint32_t)cur, step);
	if (f_opendir(&dir, play_dir) != FR_OK)
		return 0;
	while (next_entry(&seen))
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
	static char best[256], edge[256];
	int seen = 0, cur = 0, have = 0, have_edge = 0;
	np_idx = np_total = 0;
	if (f_opendir(&dir, play_dir) != FR_OK)
		return 0;
	while (next_entry(&seen)) {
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
	f_closedir(&dir);
	if (how == PICK_SHUFFLE || how == PICK_UNSHUFFLE)
		return pick_shuffled(cur, how == PICK_SHUFFLE ? 1 : -1);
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

/* strip a leading "001 - " and the extension for display */
static void pretty_name(char *out, int cap, const char *name)
{
	const char *s = name;
	int i = 0;
	while (s[i] >= '0' && s[i] <= '9')
		i++;
	if (i && s[i] == ' ' && s[i + 1] == '-' && s[i + 2] == ' ')
		s += i + 3;
	else if (i == 3 && s[i] == ' ' && s[i + 1])
		s += i + 1;
	int n = 0;
	for (; s[n] && n < cap - 1; n++)
		out[n] = s[n];
	out[n] = 0;
	char *dot = 0;
	for (int k = 0; out[k]; k++)
		if (out[k] == '.')
			dot = &out[k];
	if (dot)
		*dot = 0;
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
	for (int y = 0; y < LCD_H; y++)
		if ((p = g_line(y)))
			for (int x = 0; x < LCD_W; x++) {
				if (home) {
					p[x] = pal[art_wall.px[y][x / 2] >> (x & 1) * 4 & 15];
					continue;
				}
				const uint8_t *c = art_boot.pal[art_boot.px[y][x]];
				p[x] = RGB(c[0], c[1], c[2]);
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
	nent = 0;
	for (; *ln; ln = nl) {
		for (nl = ln; *nl && *nl != '\n'; nl++)
			;
		if (*nl)
			*nl++ = 0;
		char *v = strchr(ln, '=');
		if (!v)
			continue;
		char *e = v++;
		while (e > ln && e[-1] == ' ')
			e--;
		*e = 0;
		while (*v == ' ')
			v++;
		for (e = v + strlen(v); e > v && (uint8_t)e[-1] <= ' ';)
			*--e = 0;
		if (!strcmp(ln, "title") && *v) {
			strncpy(os_name, v, sizeof(os_name) - 1);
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
	disk_forget();
	FRESULT fr = f_mount(&fs, "", 1);
	tele.mount = fr;
	mounted = fr == FR_OK;
	if (mounted)
		style_load();
	return mounted;
}

/* ---------- shared drawing ---------- */

static char toast[40];
static uint32_t toast_t, vol_t, scroll_t;
static int vol_on, scroll_px;

/* Text that scrolls when it does not fit: scroll_px runs while the screen is idle. */
static int marquee(const struct font *f, int x, int y, int w, const char *s, uint16_t c, int moving)
{
	int tw = g_width(f, s), off = 0;
	if (tw > w && moving) {
		int span = tw + 24;
		off = scroll_px < 20 ? 0 : (scroll_px - 20) % (span + 20);
		if (off > span)
			off = 0;
		g_clipx(x, x + w);
		g_text(f, x - off + span, y, s, c);
	}
	g_clipx(x, x + w);
	g_text(f, x - off, y, s, c);
	g_clipx(0, LCD_W);
	return tw > w;
}

static void overlay(void)
{
	if (vol_on) {
		char b[4];
		num_str(b, (uint32_t)vol);
		g_rrect(8, 130, 112, 24, 8, g_mix(T->surface, T->text, 2));
		g_icon(&s_vol, 14, 136, T->accent);
		g_rrect(31, 139, 64, 6, 3, T->bg);
		g_rrect(31, 139, 64 * vol / VOLMAX, 6, 3, T->accent);
		g_text(&f_body, 115 - g_width(&f_body, b), 134, b, T->text);
	} else if (toast[0]) {
		int w = g_width(&f_body, toast);
		if (w > 106)
			w = 106;
		g_rrect(64 - w / 2 - 8, 132, w + 16, 21, 8, T->accent);
		g_clipx(64 - w / 2, 64 + w / 2 + 1);
		g_text(&f_body, 64 - w / 2, 135, toast, T->sel_text);
		g_clipx(0, LCD_W);
	}
}

/* reconnecting is not counted: it goes on in the background and lets the screen go dark */
static int busy_bt(void) { return bt_state == BT_STARTING || bt_state == BT_SCANNING || (bt_state == BT_CONNECTING && !bt_retry); }
static int bt_failed; /* the last try to connect did not work: the Bluetooth screen says what to do */

/* three dots, one lit in turn */
static void dots(int x, int y, uint16_t on, uint16_t off)
{
	int k = (int)(clock_ms() / 300 % 3);
	for (int i = 0; i < 3; i++)
		g_rrect(x + i * 6, y, 4, 4, 2, i == k ? on : off);
}

/* stays in the header until the headphones are back or the user has decided */
static void away_banner(void)
{
	int busy = bt_retry || bt_state == BT_CONNECTING || bt_state == BT_STARTING;
	if (!bt_away || (!busy && bt_away != BTA_LOST))
		return;
	g_rrect(1, 1, 102, 16, 7, T->accent);
	g_text(&f_body, busy ? 5 : 52 - g_width(&f_body, "Headphones lost") / 2, 1, busy ? "Reconnecting" : "Headphones lost", T->sel_text);
	if (busy)
		dots(84, 7, T->sel_text, g_mix(T->accent, T->sel_text, 6));
}

/* ---------- home ---------- */

static char np_name[64];
static int np_paused, np_bar[NBANDS], np_sec, np_fill;
static const char *np_title(void) { return playing && player_title[0] ? player_title : np_name; }

static const struct { const struct icon *i; const char *name; uint16_t c; } tiles[NHOME] = {
	{ &i_music, "Music", RGB(0xff, 0x6b, 0x8b) },    { &i_bt, "Bluetooth", RGB(0x5a, 0xb8, 0xff) },
	{ &i_now, "Now playing", RGB(0x5b, 0xd6, 0x9a) }, { &i_mic, "Recorder", RGB(0xff, 0xa9, 0x4d) },
	{ &i_theme, "Style", RGB(0xc0, 0x8b, 0xff) },    { &i_gear, "Settings", RGB(0x9f, 0xb4, 0xd8) },
	{ &i_power, "Power", RGB(0xff, 0x7a, 0x66) },
};

static uint16_t tile_color(int i, int s)
{
	return s ? T->sel_text : theme_idx == 4 ? T->text : !theme_idx || theme_idx == 5 || theme_idx == NTHEMES ? T->accent : tiles[i].c;
}

static void tile(int i, int x, int y, int w, int h, int r)
{
	g_alpha = (have_wall || (have_wall_art && !theme_idx)) && i != sel ? 10 : 16;
	g_rrect(x, y, w, h, r, i == sel ? T->accent : T->surface);
	g_alpha = 16;
}

static void scene_home(void)
{
	ui_status(os_name);
	for (int i = 0; i < 2; i++) {
		int x = 3 + i * 62, s = i == sel;
		const char *sub = i == H_MUSIC ? (mounted ? "SD card" : "No card")
			: bt_state == BT_CONNECTED ? bt_devs[bt_cur].name : bt_retry ? "Waiting" : bt_state == BT_CONNECTING ? "Connecting" : bt_state == BT_OFF ? "Off" : "On";
		tile(i, x, 20, 60, 60, 10);
		g_icon(tiles[i].i, x + 14, 18, tile_color(i, s));
		g_text(&f_body, x + 30 - g_width(&f_body, tiles[i].name) / 2, 48, tiles[i].name, s ? T->sel_text : T->text);
		int w = g_width(&f_body, sub);
		marquee(&f_body, w > 52 ? x + 4 : x + 30 - w / 2, 62, 52, sub, s ? T->sel_text : T->dim, s);
	}
	int s = sel == H_NOW, has = playing || play_name[0];
	tile(H_NOW, 3, 83, 122, 35, 10);
	g_icon(&i_now, 8, 88, tile_color(H_NOW, s));
	marquee(&f_body, 39, 85, 80, has ? np_title() : "Nothing yet", s ? T->sel_text : T->text, s);
	marquee(&f_body, 39, 100, 80, !has ? "Pick a song" : !playing ? "Continue" : np_paused ? "Paused" : player_artist[0] ? player_artist : "Playing",
	        s ? T->sel_text : T->dim, 0);
	for (int i = H_REC; i <= H_POWER; i++) {
		int x = 3 + (i - H_REC) * 31;
		tile(i, x, 121, 29, 26, 8);
		g_icon(tiles[i].i, x + 3, 122, tile_color(i, i == sel));
	}
	if (sel >= H_REC)
		g_text(&f_body, 64 - g_width(&f_body, tiles[sel].name) / 2, 145, tiles[sel].name, T->text);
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
#define NSETTINGS 9
static const char *const sleep_name[] = { "Off", "15 m", "30 m", "60 m" };
static int sleep_i; /* minutes / 15, 3 = 60 */
static uint32_t sleep_t;
static int glide; /* the highlight is this many pixels short of its row */
static const char *const mode_name[NMODES] = { "In order", "Repeat", "One", "Shuffle" };
static const char *const off_name[NSCROFF] = { "Never", "15 s", "30 s", "60 s" };
static const uint8_t off_secs[NSCROFF] = { 0, 15, 30, 60 };

static int bt_ready(void) { return bt_state >= BT_IDLE && bt_state <= BT_CONNECTED; }

static int list_count(void)
{
	switch (screen) {
	case S_MUSIC: return nent;
	case S_BT: return bt_ready() ? bt_ndev + 2 : 1; /* switch, devices, search */
	case S_DEV:
	case S_OUT: return 2;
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
		it->icon = ISDIR(i) ? &s_folder : &s_note;
		if (ISDIR(i)) {
			strncpy(buf, NAME(i), 63);
			buf[63] = 0;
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
	default: {
		static const char *const lbl[NSETTINGS] = { "Mode", "Sleep in", "Brightness", "Screen", "Autopause", "BT at start",
			"Battery", "SD card", "Version" };
		static const struct icon *const ic[NSETTINGS] = { &s_repeat, &s_star, &s_sun, &s_moon, &s_pause, &s_bt, &s_bolt, &s_card, &s_orbit };
		it->icon = i == 0 && mode == M_SHUFFLE ? &s_shuffle : ic[i];
		it->label = lbl[i];
		it->meta = buf;
		switch (i) {
		case 0: it->meta = mode_name[mode]; break;
		case 1: it->meta = sleep_name[sleep_i]; break;
		case 2: num_str(buf, (uint32_t)backlight); break;
		case 3: it->meta = off_name[scr_off]; break;
		case 4: it->meta = jack_guard ? "On" : "Off"; break;
		case 5: it->meta = bt_auto ? "On" : "Off"; break;
		case 6:
			if (usb_powered()) {
				it->meta = "USB";
			} else {
				num_str(buf, (uint32_t)battery_level() * 20);
				strcpy(buf + strlen(buf), "%");
			}
			break;
		case 7:
			if (!mounted) {
				it->meta = "None";
			} else {
				num_str(buf, (sd_sectors / 1000 * 512 + 500000) / 1000000);
				strcpy(buf + strlen(buf), " GB");
			}
			break;
		default: it->meta = VERSION;
		}
	}
	}
}

/* room for the label: the row minus icon and value */
static int label_x(const struct item *it) { return it->icon || screen == S_STYLE ? 27 : 11; }
static int label_w(const struct item *it)
{
	int mw = it->busy ? (it->icon ? 0 : 16) : it->swatch ? 22 : g_width(&f_body, it->meta);
	return 111 - label_x(it) - (mw ? mw + 5 : 0);
}

/* what to do next, below a short list */
static void bt_help(int n)
{
	const char *a, *b;
	if (screen == S_OUT) {
		a = "The music waits";
		b = "for the headphones";
	} else if (bt_ready() && n <= 4 && bt_state != BT_CONNECTED && bt_state != BT_CONNECTING && (bt_failed || bt_state == BT_SCANNING || !bt_ndev)) {
		a = bt_failed ? "Set pairing mode," : "Put headphones in";
		b = bt_failed ? "then press Play" : "pairing mode";
	} else {
		return;
	}
	g_text(&f_body, 64 - g_width(&f_body, a) / 2, 118, a, T->dim);
	g_text(&f_body, 64 - g_width(&f_body, b) / 2, 134, b, T->dim);
}

static void scene_list(void)
{
	static const char *const none[] = { "No microSD card", "Insert one, then", "press Play" };
	int n = list_count();
	const char *t = screen == S_STYLE ? "Style" : screen == S_SETTINGS ? "Settings" : screen == S_BT ? "Bluetooth"
		: screen == S_DEV ? "Device" : screen == S_OUT ? "Play on" : loose ? "Other songs" : strcmp(cwd, "/") ? strrchr_last(cwd) : "Music";
	ui_status(t);
	if (screen == S_MUSIC && !n) {
		g_icon(&i_music, 48, 44, T->accent);
		for (int i = 0; i < (mounted ? 1 : 3); i++) {
			const char *s = mounted ? "No songs here" : none[i];
			g_text(&f_body, 64 - g_width(&f_body, s) / 2, 80 + i * 16, s, i ? T->dim : T->text);
		}
	}
	if (screen == S_BT && (bt_state == BT_OFF || bt_state == BT_ERROR)) {
		const char *a = bt_state == BT_OFF ? "Press Play to" : "No answer", *b = bt_state == BT_OFF ? "switch it on" : "Play: try again";
		g_icon(&i_bt, 48, 62, T->accent);
		g_text(&f_body, 64 - g_width(&f_body, a) / 2, 98, a, T->dim);
		g_text(&f_body, 64 - g_width(&f_body, b) / 2, 113, b, T->dim);
	}
	if (screen == S_BT || screen == S_OUT)
		bt_help(n);
	if (n && !(screen == S_MUSIC && !nent))
		g_rrect(4, 21 + (sel - top) * 23 - glide, LCD_W - 12, 21, 7, T->sel);
	for (int i = top; i < n && i <= top + ROWS; i++) {
		char buf[64];
		struct item it;
		int y = 21 + (i - top) * 23, s = i == sel;
		if (y >= LCD_H)
			break;
		list_item(i, &it, buf);
		uint16_t c = s ? T->sel_text : T->dim;
		if (it.icon && it.busy) /* in place of the icon, so that the name keeps its room */
			dots(9, y + 8, s ? T->sel_text : T->accent, g_mix(s ? T->sel : T->bg, c, 6));
		else if (it.icon)
			g_icon(it.icon, 11, y + 4, s ? T->sel_text : T->accent);
		marquee(&f_body, label_x(&it), y + 2, label_w(&it), it.label, s ? T->sel_text : T->text, s);
		if (it.busy && !it.icon)
			dots(95, y + 8, c, g_mix(s ? T->sel : T->bg, c, 6));
		else if (it.swatch) { /* the theme's own colors: background, highlight, second color */
			g_rrect(88, y + 5, 24, 11, 5, it.swatch->text);
			g_rrect(89, y + 6, 22, 9, 4, it.swatch->bg);
			g_rrect(92, y + 8, 7, 5, 2, it.swatch->accent);
			g_rrect(101, y + 8, 7, 5, 2, it.swatch->glow);
		} else
			g_text(&f_body, 111 - g_width(&f_body, it.meta), y + 2, it.meta, c);
	}
	if (n > ROWS) { /* scrollbar */
		int h = 136 * ROWS / n < 14 ? 14 : 136 * ROWS / n;
		g_rrect(LCD_W - 5, 21, 3, 136, 1, T->surface);
		g_rrect(LCD_W - 5, 21 + (136 - h) * top / (n - ROWS), 3, h, 1, T->dim);
	}
}

/* ---------- folder tiles ---------- */

/* cover.bmp in a folder (96x96, 24-bit) is its picture; without one the tile shows a folder. */
#define COVER 96
#define CSLOTS 4
static struct { FIL f; uint32_t off; int idx; } cov[CSLOTS]; /* idx: entry + 1, negative = no picture */

static void covers_forget(void)
{
	for (int i = 0; i < CSLOTS; i++)
		cov[i].idx = 0;
}

static void tile_box(int i, int *x, int *y, int *w, int *h)
{
	int big = nent == 1;
	*x = big ? 10 : 3 + ((i - top) & 1) * 62;
	*y = big ? 21 : 20 + ((i - top) >> 1) * 70;
	*w = big ? 108 : 60;
	*h = big ? 133 : 68;
}

/* the picture at full size, or half size with neighbouring pixels averaged */
static int cover_draw(int i, int x, int y, int half)
{
	static char path[300];
	int k = i % CSLOTS, size = COVER >> half;
	uint16_t *p, any = 0;
	UINT br;
	for (int l = 0; l < size; l++)
		any |= g_line(y + l) != 0;
	if (!any)
		return 1;
	if (cov[k].idx != i + 1 && cov[k].idx != -(i + 1)) {
		cov[k].idx = -(i + 1);
		if (!ISDIR(i) || strlen(cwd) + strlen(NAME(i)) + 12 > sizeof(path))
			return 0;
		path_join(path, cwd, NAME(i));
		strcpy(path + strlen(path), "/cover.bmp");
		if (bmp_open(&cov[k].f, path, COVER, COVER)) {
			cov[k].idx = i + 1;
			cov[k].off = bmp_off;
		}
	}
	if (cov[k].idx < 0)
		return 0;
	for (int l = size - 1; l >= 0; l--) { /* stored bottom row first */
		uint16_t sum[COVER / 2][3];
		if (!(p = g_line(y + l)))
			continue;
		memset(sum, 0, sizeof(sum));
		for (int n = half; n >= 0; n--) {
			uint32_t at = cov[k].off + (uint32_t)(COVER - 1 - (l << half) - n) * COVER * 3;
			if ((f_tell(&cov[k].f) != at && f_lseek(&cov[k].f, at) != FR_OK) ||
			    f_read(&cov[k].f, bmp_row, COVER * 3, &br) != FR_OK || br != COVER * 3) {
				cov[k].idx = -(i + 1);
				return 0;
			}
			for (int b = 0; half && b < COVER * 3; b++)
				sum[b / 6][b % 3] = (uint16_t)(sum[b / 6][b % 3] + bmp_row[b]);
		}
		for (int c = 0; c < size; c++)
			p[x + c] = half ? RGB(sum[c][2] >> 2, sum[c][1] >> 2, sum[c][0] >> 2)
				: RGB(bmp_row[3 * c + 2], bmp_row[3 * c + 1], bmp_row[3 * c]);
	}
	return 1;
}

static void scene_grid(void)
{
	ui_status(at_top() ? "Music" : strrchr_last(cwd));
	for (int i = top; i < nent && i < top + CSLOTS; i++) {
		int x, y, w, h, s = i == sel, half = nent > 1, size = COVER >> half;
		tile_box(i, &x, &y, &w, &h);
		g_rrect(x, y, w, h, 10, s ? T->sel : T->surface);
		int px = x + 6, py = y + (half ? 4 : 6);
		if (!cover_draw(i, px, py, half)) {
			g_rrect(px, py, size, size, 7, g_mix(T->surface, T->accent, s ? 2 : 4));
			g_icon(ISDIR(i) ? &i_folder : &i_music, px + size / 2 - 16, py + size / 2 - 16, s ? T->text : T->accent);
		}
		int tw = g_width(&f_body, NAME(i)), room = w - 8;
		marquee(&f_body, tw > room ? x + 4 : x + w / 2 - tw / 2, y + h - (half ? 16 : 24), room, NAME(i), s ? T->sel_text : T->text, s);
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
	for (int y = VIZ_TOP; y < VIZ_END; y++)
		if ((p = g_line(y)))
			viz_row(y, p);
	num_str(a, (uint32_t)np_idx + 1);
	strcpy(a + strlen(a), " / ");
	num_str(b, (uint32_t)np_total);
	strcpy(a + strlen(a), b);
	ui_status(a);
	if (mode)
		g_icon(mode == M_SHUFFLE ? &s_shuffle : &s_repeat, 12 + g_width(&f_body, a), 4, T->accent);
	int tw = g_width(&f_bold, np_title());
	marquee(&f_bold, tw > LCD_W - 12 ? 6 : 64 - tw / 2, 126, LCD_W - 12, np_title(), T->text, !np_paused);
	time_str(a, player_secs);
	time_str(b, player_total_secs);
	g_text(&f_body, 5, 144, a, T->dim);
	g_text(&f_body, LCD_W - 5 - g_width(&f_body, b), 144, b, T->dim);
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

static void draw(int y, int h)
{
	if (!dark && screen != S_REC)
		gfx_paint(scene, y, h);
}
static void draw_screen(void)
{
	if (np_open)
		viz_begin();
	draw(0, LCD_H);
}

static void show_toast(const char *s)
{
	strncpy(toast, s, sizeof(toast) - 1);
	toast_t = clock_ms();
	vol_on = 0;
	draw(125, 35);
}

static void show_volume(void)
{
	toast[0] = 0;
	vol_on = 1;
	vol_t = clock_ms();
	draw(125, 35);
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

/* ---------- Bluetooth events ---------- */

static uint32_t wake_t;
static int req, stop_req, open_rec; /* what to do once the player returns */
static int bt_auto_scan; /* looking for a first device */
static int bt_auto_sel;  /* move the highlight to: 1 = a known device, 2 = the first new one */
static int bt_resume;    /* the pause came from losing the headphones: go on when they are back */
static int remote;       /* the injected key is meant for the player, whatever the screen shows */
static int remote_next;  /* ..and this one is still to be injected */
static int out_screen, out_sel, out_top;

static void play_request(const char *d, const char *name, uint32_t pos, uint32_t secs);

/* Play pressed while the headphones are away: wait for them, or use the speaker on purpose. */
static void out_open(void)
{
	out_screen = screen;
	out_sel = sel;
	out_top = top;
	screen = S_OUT;
	sel = top = np_open = scroll_px = 0;
	draw_screen();
}

static void out_close(void)
{
	screen = out_screen;
	sel = out_sel;
	top = out_top;
	np_open = playing;
	scroll_px = 0;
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
	if (dark) {
		dark = 0;
		draw_screen();
		backlight_on((uint8_t)backlight);
	}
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
				out_close();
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
			if (e != BTE_MOVED)
				show_toast(e == BTE_LOST ? "Headphones lost" : "Disconnected");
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
					out_open();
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
	if (bt_auto_scan && bt_state == BT_IDLE && bt_idle_ms() > 600) { /* switched on, nothing known */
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
		if (screen == S_DEV && dev >= bt_ndev)
			screen = S_BT;
		if (screen == S_BT && sel >= list_count())
			sel = list_count() - 1;
		if (screen == S_BT && top > sel)
			top = sel;
		if (np_open)
			draw(0, HDR_H);
		else if (screen == S_BT || (list && (screen == S_HOME || screen == S_OUT)))
			draw_screen();
		else if (list || waiting)
			draw(0, HDR_H);
	}
}

/* overlay expiry; screen timeout; scrolling titles; Bluetooth. Draws what changed. */

static int req;
static void play_request(const char *d, const char *name, uint32_t pos, uint32_t secs);

/* Endurance test: the player's screen stays on and the last chosen song and what follows it play on
 * and on, through whatever is connected; a pause (the jack was used) ends by itself. */
static void soak_tick(uint32_t now)
{
	static uint32_t t;
	wake_t = now;
	sleep_i = 0;
	if (now - t < 2000)
		return;
	t = now;
	if (!playing && !req && play_name[0]) {
		play_request(play_dir, play_name, 0, 0);
	} else if (playing && (!np_open || dark)) {
		np_open = 1;
		dark = 0;
		draw_screen();
		backlight_on((uint8_t)backlight);
	} else if (playing && np_paused) {
		key_inject = KEY_PLAY;
	}
}

static void ticks(void)
{
	tele_update();
	bt_tick();
	uint32_t now = clock_ms(); /* not earlier: a message shown by bt_tick() would lie in the future */
	keys_seek = playing && np_open; /* there, holding Next / Prev winds */
	if (soak)
		soak_tick(now);
	if (sleep_i && now - sleep_t > (sleep_i == 3 ? 60u : sleep_i * 15u) * 60000u) {
		sleep_i = 0;
		settings_save();
		power_sleep();
	}
	if ((vol_on && now - vol_t > 1500) || (toast[0] && now - toast_t > 2000)) {
		vol_on = 0;
		toast[0] = 0;
		draw(125, 35);
	}
	if (busy_bt())
		wake_t = now;
	if (!dark && off_secs[scr_off] && now - wake_t > off_secs[scr_off] * 1000u) {
		dark = 1;
		backlight_on(0);
	}
	if (!dark && now - scroll_t > 45) {
		scroll_t = now;
		scroll_px++;
		if (np_open) {
			if (!np_paused && g_width(&f_bold, np_title()) > LCD_W - 12)
				draw(126, 18);
		} else if (screen == S_HOME) {
			if (sel == H_NOW && g_width(&f_body, np_title()) > 80 && (playing || play_name[0]))
				draw(85, 16);
			else if (sel == H_BT && bt_state == BT_CONNECTED && g_width(&f_body, bt_devs[bt_cur].name) > 52)
				draw(62, 16);
		} else if (screen == S_MUSIC && grid) {
			int x, y, w, h;
			tile_box(sel, &x, &y, &w, &h);
			if (g_width(&f_body, NAME(sel)) > w - 8 && !vol_on && !toast[0])
				draw(y + h - (nent > 1 ? 16 : 24), 16);
		} else if (sel < list_count() && !vol_on && !toast[0] && screen != S_REC) {
			char buf[64];
			struct item it;
			list_item(sel, &it, buf);
			if (g_width(&f_body, it.label) > label_w(&it))
				draw(21 + (sel - top) * 23, 21);
		}
	}
}

/* 1 = this press only woke the screen */
static int wake(int k)
{
	if (k == KEY_NONE)
		return 0;
	wake_t = clock_ms();
	tele.last_key = (uint32_t)k;
	tele.keys++;
	if (!dark)
		return 0;
	dark = 0;
	draw_screen();
	backlight_on((uint8_t)backlight);
	return k != KEY_VOLUP && k != KEY_VOLDN;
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
	memset(np_bar, 0, sizeof(np_bar));
	np_paused = 0;
	np_sec = -1;
	scroll_px = 0;
	draw_screen();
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

/* Called for every piece of sound (26 ms). Draws the visualizer in slices for as long as the sound
 * can spare: the picture rate gives way, never the music. */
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
		draw(row, h);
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
		out_open();
}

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
	if (k == KEY_POWER)
		return 0;
	if (np_open) {
		if (k != KEY_BACK)
			return k == KEY_PLAY && np_paused && bt_away && guard_jack() != JACK_PHONES ? out_open(), 1 : 0;
		np_open = 0;
		scroll_px = 0;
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
	int bad = 0;
	playing = np_open = 1;
	for (;;) {
		if (req) {
			strcpy(play_dir, req_dir);
			strcpy(play_name, req_name);
			player_resume_pos = req_pos;
			player_resume_secs = req_secs;
			req = stop_req = 0;
			np_open = 1;
		}
		pick(PICK_NONE, 0);
		path_join(path, play_dir, play_name);
		pretty_name(np_name, sizeof(np_name), play_name);
		np_fill = 0;
		if (clock_ms() - save_t > 10000) { /* a sudden power loss comes back to this song; not for quick skips */
			save_t = clock_ms();
			player_pos = player_resume_pos;
			player_secs = player_resume_secs;
			settings_save();
		}
		int r = player_play(path, &np_ui);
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
		if (r == PLAYER_ERROR) { /* unreadable file: say so and move on, but never loop forever */
			show_toast("Can't play file");
			if (++bad > np_total)
				break;
		} else {
			bad = 0;
		}
		if (r == PLAYER_DONE && mode == M_ONE)
			continue;
		if (r == PLAYER_PREV && player_secs > 3) /* first press restarts the song, second goes back */
			continue;
		int ok = mode == M_SHUFFLE ? pick(r == PLAYER_PREV ? PICK_UNSHUFFLE : PICK_SHUFFLE, 1)
			: r == PLAYER_PREV ? pick(PICK_PREV, 1)
			: pick(PICK_NEXT, mode == M_REPEAT || soak || r == PLAYER_NEXT);
		if (!ok)
			break;
	}
	if (screen == S_OUT)
		out_close();
	playing = np_open = bt_resume = 0;
	if (bt_away && !bt_retry && bt_state != BT_CONNECTING && screen != S_BT)
		bt_stop();
	guard_off();
	settings_save();
	draw_screen();
}

/* ---------- navigation ---------- */

static void go(int s, int row)
{
	screen = s;
	sel = row;
	top = 0;
	scroll_px = 0;
	if (sel >= ROWS)
		top = sel - ROWS + 1;
	draw_screen();
}

static void go_home(void) { go(S_HOME, home_sel); }

static void open_music(void)
{
	screen = S_MUSIC;
	scroll_px = 0;
	if (!playing && (mounted || try_mount())) {
		settings_load();
	}
	FILINFO *fi = &fno;
	loose = 0;
	strcpy(cwd, mounted && f_stat("/Music", fi) == FR_OK ? "/Music" : "/");
	load_dir();
	if (!nent && !playing) { /* card pulled or swapped since the last mount */
		try_mount();
		strcpy(cwd, mounted && f_stat("/Music", fi) == FR_OK ? "/Music" : "/");
		load_dir();
	}
	draw_screen();
	if (truncated)
		show_toast("Folder too big");
}

static void go_parent(void)
{
	static char was[256];
	strcpy(was, strrchr_last(cwd));
	char *p = strrchr_last_slash(cwd);
	if (p == cwd)
		p[1] = 0;
	else if (p)
		*p = 0;
	load_dir();
	for (int i = 0; i < nent; i++) /* land on the folder we came from */
		if (!strcmp(NAME(i), was)) {
			sel = i;
			top = grid ? i / 2 * 2 : i > 2 ? i - 2 : 0;
		}
	draw_screen();
}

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
	scroll_px = 0;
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
			} else if (play_name[0] && (mounted || try_mount())) {
				play_request(play_dir, play_name, play_pos, play_secs);
			} else {
				open_music();
			}
			break;
		case H_REC:
			if (!mounted && !try_mount()) {
				show_toast("Insert a card");
				break;
			}
			open_rec = 1;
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
		} else if (pool[ent[sel]] == 'l') {
			loose = 1;
			load_dir();
			draw_screen();
			if (truncated)
				show_toast("Folder too big");
		} else if (ISDIR(sel)) {
			static char np[256];
			if (strlen(cwd) + strlen(NAME(sel)) + 2 > sizeof(np))
				break;
			path_join(np, cwd, NAME(sel));
			strcpy(cwd, np);
			load_dir();
			draw_screen();
			if (truncated)
				show_toast("Folder too big");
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
			bt_failed = 0;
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
		out_close();
		break;
	case S_DEV:
		if (sel)
			bt_forget(dev);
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
	case S_SETTINGS:
		switch (sel) {
		case 0: mode = (mode + 1) % NMODES; break;
		case 1:
			sleep_i = (sleep_i + 1) % 4;
			sleep_t = clock_ms();
			break;
		case 2:
			backlight = backlight >= 10 ? 2 : backlight + 1;
			backlight_on((uint8_t)backlight);
			break;
		case 3: scr_off = (scr_off + 1) % NSCROFF; break;
		case 4: jack_guard = !jack_guard; break;
		case 5: bt_auto = !bt_auto; break;
		case 7:
			if (!playing)
				show_toast(try_mount() ? "Card ready" : "No card found");
			break;
		}
		draw_screen();
		break;
	}
}

static void back(void)
{
	scroll_px = 0;
	if (screen == S_HOME) {
		if (playing) {
			np_open = 1;
			draw_screen();
		}
	} else if (screen == S_MUSIC && loose) {
		loose = 0;
		load_dir();
		sel = nent ? nent - 1 : 0;
		top = sel / 2 * 2;
		draw_screen();
	} else if (screen == S_MUSIC && !at_top()) {
		go_parent();
	} else if (screen == S_DEV) {
		go(S_BT, dev + 1);
	} else if (screen == S_OUT) {
		out_close();
	} else {
		if (screen == S_BT && bt_away == BTA_MOVED && !bt_retry && bt_state != BT_CONNECTING)
			bt_reconnect(); /* searched and chose nothing: back to the ones from before */
		if (screen != S_MUSIC)
			settings_save();
		go_home();
	}
}

/* one key press on any screen except the player's own and the recorder */
static void ui_key(int k)
{
	int n, old = sel, was = top;
	bt_auto_sel = 0; /* the user is choosing now */
	switch (k) {
	case KEY_VOLUP: volume_step(1); return;
	case KEY_VOLDN: volume_step(-1); return;
	case KEY_PLAY: activate(); return;
	case KEY_BACK: back(); return;
	}
	if (screen == S_HOME) {
		home_key(k);
	} else if (screen == S_MUSIC && grid) {
		if (k == KEY_NEXT && nent == 1) {
			activate();
			return;
		}
		if (k == KEY_PREV && !sel) {
			back();
			return;
		}
		if (k == KEY_NEXT)
			sel = (sel + 1) % nent;
		else if (k == KEY_PREV)
			sel--;
		else if (k == KEY_DOWN)
			sel = sel + 2 < nent ? sel + 2 : sel / 2 < (nent - 1) / 2 ? nent - 1 : sel & 1 && nent > 1;
		else if (k == KEY_MENU)
			sel = sel > 1 ? sel - 2 : (nent - 1) / 2 * 2 + (sel & 1) < nent ? (nent - 1) / 2 * 2 + (sel & 1) : nent - 1;
		if (sel < top || sel >= top + CSLOTS)
			top = sel < top ? sel / 2 * 2 : sel / 2 * 2 - 2;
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
		sel = k == KEY_MENU ? (sel ? sel - 1 : n - 1) : (sel + 1) % n;
		if (sel < top)
			top = sel;
		if (sel >= top + ROWS)
			top = sel - ROWS + 1;
	}
	if (sel != old && top == was && screen != S_HOME && !grid_on() && (sel - old == 1 || old - sel == 1)) {
		int d = sel - old, y = 21 + ((d > 0 ? old : sel) - top) * 23; /* the highlight slides over */
		scroll_px = 0;
		for (int i = 0; i < 4; i++) {
			static const uint8_t left[4] = { 15, 7, 2, 0 };
			glide = d * left[i];
			draw(y, 44);
			if (left[i])
				delay(9);
		}
	} else if (sel != old) {
		scroll_px = 0;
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

void *main(void)
{
	wdt_arm();
#ifndef SIM
	crash_init(tele.crash);
#endif
	/* DMA block out of reset + clock on (SD, audio, mic) */
	CMU_DEVCLKEN |= 1;
	RMU_CTL |= 1;
	cpu_clock_mhz(96);
	lcd_init();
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
		settings_load();
		pretty_name(np_name, sizeof(np_name), play_name);
	}
	apply_volume();
	if (mounted && bmp_open(&boot_img, "/Style/boot.bmp", LCD_W, LCD_H)) {
		gfx_paint(scene_boot_img, 0, LCD_H);
		f_close(&boot_img);
		delay(1500);
	} else if (have_boot_art) {
		while (clock_ms() - shown < 2200)
			delay(5);
	} else {
		boot_anim(33);
	}
	backlight_on((uint8_t)backlight);
	if (bt_auto)
		bt_power(1);
	wake_t = clock_ms();
	go_home();

	for (;;) {
		wdt_feed();
		if (req) {
			run_player();
			continue;
		}
		if (open_rec) {
			open_rec = 0;
			screen = S_REC;
			guard_free = 1; /* recordings are played back here without the choice of the music screen */
			recapp_open();
		}
		int k = keys_poll();
		if (screen == S_REC) { /* the recorder animates on its own, keys or not */
			tele_update();
			bt_poll();
			wake_t = clock_ms();
			if (k == KEY_POWER)
				do_power();
			else if (k == KEY_VOLUP || k == KEY_VOLDN)
				;
			else if (k != KEY_NONE && !recapp_key(k)) {
				guard_free = 0;
				go_home();
			}
			else {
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
