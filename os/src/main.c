/* Shell: Home / Music / Bluetooth / Now playing / Recorder / Radio / Settings.
 * M = up, VOL = down, Next / Prev = right / left, Play = open, Back = back, hold Back = power.
 * Music keeps playing while other screens are used: the player calls back into the interface. So does the radio,
 * which needs only a look now and then (air_tick()).
 * Every screen is one scene function drawn through gfx.c. The rest is elsewhere: the folders in library.c, what is
 * remembered in settings.c, pictures in style.c and covers.c. */
#include <string.h>
#include "ui.h"
#include "viz.h"
#include "keys.h"
#include "audio.h"
#include "player.h"
#include "guard.h"
#include "power.h"
#include "chime.h"
#include "powermenu.h"
#include "recapp.h"
#include "recorder.h"
#include "radio.h"
#include "tapes.h"
#include "air.h"
#include "bt.h"
#include "crash.h"
#include "shuffle.h"
#include "library.h"
#include "lists.h"
#include "lyrics.h"
#include "settings.h"
#include "eq.h"
#include "covers.h"
#include "style.h"
#include "nand.h"
#include "sd.h"
#include "trial.h"
#include "app.h"
#include "alarm.h"
#include "usbdev.h"
#include "files.h"
#include "steps.h"
#include "wires.h"

#ifdef SIM
#define RESULT
#else
#define RESULT __attribute__((section(".bss.result"), aligned(4)))
#endif

enum { S_HOME, S_MUSIC, S_BT, S_DEV, S_REC, S_STYLE, S_SETTINGS, S_OUT, S_SONG, S_ASK, S_RADIO, S_MORE, S_APP };
enum { H_MUSIC, H_BT, H_NOW, H_MORE, H_RADIO, H_SETTINGS, H_POWER, NHOME };
#define SLIDE_MS 80 /* a quarter of it is over with the first picture */
#define HICODE __attribute__((noinline, section(".hicode"))) /* there is no room for more beside the rest (link.ld) */
#define SELDOM __attribute__((noinline, section(".more")))   /* ..and this is in the slowest memory */
#ifdef SIM
#define MORE
#else
#define MORE __attribute__((noinline, section(".more.main")))
#endif

static int sel, top, screen = S_HOME, home_sel, dev;
static int vol; /* what is heard: set.vol, or the headphones' own */
int playing;         /* a track is loaded (it may be paused) */
static int np_open;  /* ..and its screen is showing */
static int opening;  /* ..or will, from its first sound on. The list stays in use until then: the file may be one of
                      * many that cannot be played, or begin with a lot of something else */
static int live;     /* the player holds an open song.. */
int np_paused;        /* ..which is paused */
static int on_air;   /* the radio is in use, whatever screen is showing.. */
int air_paused;      /* ..and silent for now */
int dark;            /* screen switched off by the timer */
static int app_now; /* which was opened last */
static int soak;     /* endurance test, started over USB */

int sounding(void) { return (live && !np_paused) || (on_air && !air_paused); }
static int moving(void) { return np_open || screen == S_RADIO; } /* a screen with the visualizer */
int app_full;
#define APP_ALONE (app && app->alone && screen != S_REC) /* it has the sound for itself, and may be under a choice (S_OUT) */
static int app_shows(void) { return app && (screen == S_APP || screen == S_RADIO); }
static int own_page(void) { return app && screen == S_APP && !np_open && app->own; } /* its picture is not made by scene() alone, and begins again when it is asked for */

#ifdef SIM
void sim_settled(void (*redraw)(void), int moves); /* sim.c: what is on show must be what a full redraw gives */
void sim_must(int ok, const char *what);
void sim_turn(void); /* for its steps */
#endif
static void draw_screen(void);
static void redraw(void);
static void show_toast(const char *s);
static void ui_key(int k);

/* Live state at a fixed address (0x102000): the computer can read it over USB while the player runs,
 * and write .cmd to press keys or reboot. See tools/player.py. */
struct tele {
	uint32_t magic, beat, cmd, ladder, gpio1, pmukey, screen, sel, nent, last_key, keys, mount, sectors;
	uint32_t sd_retries, sd_errors, underruns, timeouts, have_vol, battery, usb, ms;
	uint32_t raw[2], poke_addr, poke_val, bt_state, bt_ndev, bt_cur, bt_abs, bt[8], playing, secs, crash[14], step, pictures;
	uint32_t radio_state, radio_khz, radio_chip, radio_at, radio_got, radio_lost; /* its registers 10 and 11; the byte of the ring being heard; RDS */
	uint32_t effort; /* where that is: what the processor has had to do (hw.h) */
	uint8_t trail[64][2]; /* screen and entry where the last buttons were pressed: number `keys` at keys % 64 */
};
volatile struct tele tele RESULT;

static void tele_update(void)
{
	tele.magic = 0x4e4f4354;
	tele.beat++;
	tele.ladder = REG(0xc0010064) & 0x3ff;
	tele.gpio1 = GPIO_IN(PIN_VOLDN);
	tele.pmukey = REG(0xc001002c);
	tele.screen = (uint32_t)(np_open || opening ? 100 : screen);
	tele.sel = (uint32_t)sel;
	tele.nent = (uint32_t)nent;
	tele.mount = (uint32_t)(stores | nand_state << 8 | nand_writable() << (16 + OWN) | !sd_locked << (16 + CARD)); /* from bit 16 on: can they be written? */
	tele.sectors = sd_sectors;
	tele.sd_retries = sd_retries;
	tele.sd_errors = sd_errors;
	tele.underruns = audio_underruns;
	tele.timeouts = audio_timeouts;
	tele.have_vol = (uint32_t)keys_have_vol;
	tele.battery = battery_raw();
	tele.usb = (uint32_t)usb_powered() | (uint32_t)usb_wish << 8;
	tele.ms = clock_ms();
	tele.bt_state = (uint32_t)bt_state;
	tele.bt_ndev = (uint32_t)bt_ndev;
	tele.bt_cur = (uint32_t)bt_cur;
	tele.bt_abs = (uint32_t)bt_abs;
	for (int i = 0; i < 8; i++)
		tele.bt[i] = bt_stat[i];
	tele.playing = (uint32_t)playing;
	tele.secs = player_secs;
	tele.radio_state = (uint32_t)radio_state;
	tele.radio_khz = radio_khz;
	tele.radio_chip = (uint32_t)radio_raw[0] << 16 | radio_raw[1];
	tele.radio_at = on_air ? (uint32_t)sound_at() : 0;
	tele.radio_got = radio_got;
	tele.radio_lost = radio_lost;
	uint32_t c = tele.cmd;
	if (c) {
		tele.cmd = 0;
		if (c == 0xadf0)
			power_recovery();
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
#define NLIMITS 4
const uint8_t limits[NLIMITS] = { VOLMAX, 25, 20, 15 };

static int coarse; /* headphones with only a few steps of their own stay this much below it */

/* Wherever a volume comes from, it gets no further than here with more than the listener's limit. */
static void apply_volume(void)
{
	int most = limits[set.limit], own = bt_state == BT_CONNECTED && bt_abs;
	if (set.vol > most)
		set.vol = (uint8_t)most;
	if (own)
		most -= coarse;
	if (vol > most)
		vol = most;
	int dac = vol ? 0x40 + vol * (0xff - 0x40) / VOLMAX : 0;
	if (own) {
		dac = 0xbe;
		bt_set_volume(vol * 127 / VOLMAX);
	}
	audio_volume((uint32_t)(fade < 20 && dac ? 0x40 + (dac - 0x40) * fade / 20 : dac));
}

/* ---------- the storages ---------- */

#define NAME 128 /* bytes of a name on show; a letter takes up to three */
static EXTRA char np_name[NAME];
static int np_bar[NBANDS]; /* the measured pitches, falling slowly */
static uint32_t budget = 5; /* ms for drawing to each piece of sound */
static int card_bad; /* there is a card, but it cannot be read */
static uint32_t card_id; /* the card this is about */

static void volume_as_set(void)
{
	if (bt_state != BT_CONNECTED)
		vol = set.vol;
	apply_volume();
}

/* What is remembered, once it is known. */
static void recall(void)
{
	if (!settings_load())
		return;
	volume_as_set();
	pretty_name(np_name, sizeof(np_name), play_name);
}

/* Is there room for a program? Not while one lies under Now playing, or while the tape records. */
static int room_for_one(void) { return !app && !app_under && !tape_on; }

int card_start(void)
{
	store_mount(CARD);
	card_id = sd_id;
	if (room_for_one()) { /* was Files cut short on one of the storages? Then it puts that in order */
		store_state[CARD] += store_state[CARD] == CUT_SHORT; /* it is asked only once: HOPELESS, if it cannot be loaded */
		if (app_load(APP_FILEJOB)) {
			app_page = JOB_MEND;
			app->open();
			app_unload();
		}
	}
	style_load();
	recall();
	return HAS(CARD);
}

/* Does this storage answer? The card may have been changed since it was last used. */
static int there(int store)
{
	return store == OWN ? HAS(OWN) : (HAS(CARD) && disk_card() == 1 && sd_id == card_id) || card_start();
}

/* ---------- shared drawing ---------- */

char toast[40];
static uint32_t toast_t, vol_t, scroll_t, scroll_ms, jump_t;
static int vol_on, jump_on; /* jump_on: the position is shown while scrolling fast */
static const char *jump_text; /* ..or in a program this */

int ui_told(void) { return vol_on || toast[0] || jump_on; }
void ui_hush(void) { vol_on = jump_on = toast[0] = 0; }

/* What is told for a moment stands in the title line, which ui_status() has left free. A page without a title, of a book or a photo,
 * makes room for it here. */
static void overlay(void)
{
	char b[24];
	if (!ui_told())
		return;
	for (int y = 0; !ui_free && y < HDR_H; y++) { /* a veil that ends softly: there may be a cover below */
		g_alpha = y < 15 ? 15 : (HDR_H - y) * 3;
		g_rect(0, y, LCD_W, 1, T->bg);
	}
	g_alpha = 16;
	ui_free = 0;
	if (vol_on) {
		num_str(b, (uint32_t)vol);
		g_icon(&s_vol, 6, 3, T->accent);
		int end = 76 * limits[set.limit] / VOLMAX;
		g_rrect(24, 6, end, 6, 3, T->line);
		g_rrect(24, 6, 76 * vol / VOLMAX, 6, 3, T->accent);
		if (set.limit) /* it goes no further */
			g_rrect(26 + end, 4, 2, 10, 1, vol + coarse < limits[set.limit] ? T->dim : T->accent);
		g_text(&f_body, 122 - g_width(&f_body, b), 2, b, T->text);
	} else if (toast[0]) {
		ui_message(toast);
	} else {
		num_str(b, (uint32_t)(win_at + sel + 1));
		strcpy(b + strlen(b), " / ");
		num_str(b + strlen(b), (uint32_t)win_all);
		ui_message(app ? jump_text : b);
	}
}

/* reconnecting is not counted: it goes on in the background and lets the screen go dark */
static int busy_bt(void) { return bt_state == BT_STARTING || bt_state == BT_SCANNING || (bt_state == BT_CONNECTING && !bt_retry); }
static int forgot; /* the connection that is ending belongs to a forgotten device */
static int bt_auto_scan; /* 1 = look for a first device; 2 = not looked for since the last was forgotten */
static int bt_failed; /* the row of the device that has not answered: the Bluetooth screen says what to do. < 0: it is being tried */

/* three dots, one lit in turn */
static void dots(int x, int y, uint16_t on, uint16_t off)
{
	int k = (int)(clock_ms() / 300 % 3);
	for (int i = 0; i < 3; i++)
		g_rrect(x + i * 5, y, 3, 3, 1, i == k ? on : off);
}

#define NP_COUNT 36 /* Now playing: the song's number begins here, after the two signs, and then who plays it.. */
#define NP_WHICH 3  /* ..after so many seconds */

/* Does the title line say that headphones are away? 2 = and that they are looked for. Those of the last time only matter once
 * somebody wants to hear something. */
static int away_shown(void)
{
	if (!bt_away || (bt_away == BTA_LAST && screen != S_OUT))
		return 0;
	return bt_retry || bt_state == BT_CONNECTING || bt_state == BT_STARTING ? 2 : bt_away == BTA_LOST;
}

/* It says so until they are back or the user has decided */
static const char *away_word(void)
{
	int busy = away_shown() - 1;
	return busy < 0 ? 0 : !busy ? "Signal lost" : np_open ? "Waiting" : "Connecting";
}

/* ---------- home ---------- */

static int np_sec, np_fill;
static const char *np_title(void) { return playing && player_title[0] ? player_title : np_name; }

const char *khz_str(char *b, uint32_t khz)
{
	num_str(b, khz / 1000);
	size_t n = strlen(b);
	b[n] = '.';
	b[n + 1] = (char)('0' + khz / 100 % 10);
	strcpy(b + n + 2, " MHz");
	return b;
}

static const struct { const struct icon *i; const char *name; struct box at; } tiles[NHOME] = {
	{ &i_notes, "Music", { 4, 19, 58, 58 } }, { &i_bt, "Bluetooth", { 66, 19, 58, 58 } }, { &i_now, "Now playing", { 4, 96, 120, 29 } },
	{ &i_more, "More", { 4, 129, 28, 28 } }, { &i_radio, "Radio", { 35, 129, 28, 28 } },
	{ &i_gear, "Settings", { 65, 129, 28, 28 } }, { &i_power, "Power", { 96, 129, 28, 28 } },
};

/* The highlight slides to the entry that was chosen last from wherever it is, also from one screen to the next. A scene draws
 * its entries twice: as if there was none, and then as they look when highlighted, but only where it is. */
static struct box from, shown; /* where it set off, and where it was drawn last */
static uint32_t slide_t;
static int left; /* of its way, in 64ths */
static struct box entry(int i);
static int list_count(void);
static int in_sight(void);
static int alone(void);
static int gap(int i);
static int moon(void) { return alone() && !cover_there(0); } /* so is the only folder, until it has a cover */

/* Before another entry or screen is drawn. in: so much smaller at first, as if it gave way */
static MORE void slide(int in)
{
	for (int i = 0; i < 4; i++)
		(&from.x)[i] = (uint8_t)((&shown.x)[i] + (i < 2 ? in : -2 * in));
	slide_t = clock_ms() - SLIDE_MS / 4;
	ui_runs = 0;
}

static MORE void under_way(void)
{
	uint32_t t = clock_ms() - slide_t;
	int rest = t < SLIDE_MS && !moving() && screen != S_APP ? (int)(SLIDE_MS - t) : 0; /* there it is left behind */
	left = rest * rest * 64 / (SLIDE_MS * SLIDE_MS);
}

static struct box mark(void) /* where it is now */
{
	struct box b = entry(sel);
	for (int i = 0; i < 4; i++) {
		uint8_t *v = &b.x + i;
		*v = (uint8_t)(*v + ((&from.x)[i] - *v) * left / 64);
	}
	return b;
}

/* The light in which the chosen entry lies: on Home a moon, in lists a bar with round ends */
static void lit(struct box b, uint16_t c, int shine) { g_lit(b.x, b.y, b.w, b.h, b.h > 26 && screen != S_HOME && !moon() ? 12 : LCD_H, c, shine); }

static void entries(void (*draw)(int i, struct box b, int s), uint16_t c)
{
	int n = list_count(), end = top + in_sight();
	int under = screen == S_HOME ? 16 : alone() ? LCD_H : 0; /* names are not in the light there, but under it */
	struct box m = shown = mark();
	lit(m, c, 1);
	for (int s = 0; s < 2; s++) {
		if (s) {
			lit(m, c, 0);
			g_only(m.x, m.y, m.w, m.h);
		}
		for (int i = top; i < n && i < end; i++) {
			struct box b = entry(i);
			int all = i == sel && !left && !under; /* of it is in the light */
			if (!gap(i) && g_hit(b.y, b.h + under) && b.x < g_x1 && b.x + b.w > g_x0 && (s || !all))
				draw(i, b, s);
		}
	}
	g_only(0, 0, LCD_W, LCD_H);
}

/* a large sign: in the accent, or as a shadow in the light, where its own glow would look like dirt */
static void sign_at(const struct icon *i, int x, int y, int s)
{
	if (!s) {
		g_sign(i, x, y, T->accent);
		return;
	}
	g_floor = 5;
	g_icon(i, x, y, T->sel_text);
	g_floor = 0;
}

static const char *bt_word(void)
{
	return bt_state == BT_CONNECTED ? bt_devs[bt_cur].name : bt_retry || bt_state == BT_CONNECTING ? "Waiting"
		: bt_state == BT_ERROR ? "No answer" : "Bluetooth";
}

static const char *music_word(void) { return stores ? "Music" : card_bad ? "Bad card" : "No card"; }

/* Home's wide tile: the station, or the song */
static const char *now_title(char *khz)
{
	if (on_air)
		return radio_name[0] ? radio_name : radio_khz && radio_state != RADIO_SEARCHING ? khz_str(khz, radio_khz) : air_paused ? "Radio" : "Searching";
	return playing || play_name[0] ? np_title() : "Choose a song";
}

/* The line in that tile: how far the song is, or where on the band the station; as it was drawn, -1 = none */
#define BAR_W 85
#define NOW_X 34
static int now_bar = -1;
static int bar_now(void)
{
	const struct region *r = &regions[set.region];
	return !on_air ? playing ? np_fill * BAR_W / (LCD_W - 16) : -1 : radio_khz ? (int)(radio_khz / FM_STEP - r->low) * BAR_W / (r->high - r->low) : -1;
}
static int now_y(void) { return tiles[H_NOW].at.y + (now_bar < 0 ? 6 : 1); } /* where its words begin */
#define BAR_Y (tiles[H_NOW].at.y + 21)
#define NAME_Y 77 /* under the two moons */
#define NAME_W 64

static void home_tile(int i, struct box b, int s)
{
	char khz[16];
	uint16_t c = s ? T->sel_text : T->accent;
	if (i == H_NOW) {
		if (sounding()) /* small bars that follow the sound */
			for (int k = 0; k < 4; k++) {
				int h = 4 + (np_bar[k * 5 + 1] + np_bar[k * 5 + 3]) * 9 / 255;
				g_rrect(b.x + 6 + k * 5, b.y + 14 - h / 2, 3, h, 1, c);
			}
		else
			sign_at(&i_now, b.x + 2, b.y + 1, s);
		ui_text(&f_body, NOW_X, now_y(), BAR_W, now_title(khz), s ? c : T->text, s);
		if (now_bar >= 0) {
			g_rect(NOW_X, BAR_Y, BAR_W, 2, s ? g_mix(T->sel, 0xffff, 9) : g_mix(T->surface, c, 4));
			g_rect(NOW_X, BAR_Y, now_bar, 2, c);
		}
		return;
	}
	const struct icon *sign = tiles[i].i;
	int note = i == H_MUSIC, air = i == H_RADIO; /* the middle by eye is not that of the picture */
	sign_at(sign, b.x + (b.w - sign->w) / 2 - note, b.y + (b.h - sign->h) / 2 + note - air, s);
	if (i <= H_BT && !s) { /* the name of the headphones may be too long: then it is there while it can move */
		const char *name = i == H_MUSIC ? music_word() : bt_word();
		int w = g_width(&f_body, name);
		if (w > NAME_W && i != sel)
			w = g_width(&f_body, name = "Connected");
		ui_text(&f_body, b.x + b.w / 2 - (w > NAME_W ? NAME_W : w) / 2, NAME_Y, NAME_W, name, T->text, i == sel);
	}
}

static void scene_home(void)
{
	char time[8];
	int now = clock_now();
	if (now >= 0)
		clock_str(time, now);
	ui_status(sel >= H_MORE ? tiles[sel].name : now < 0 ? os_name : time, sel >= H_MORE ? T->accent : T->dim); /* the small ones have no room for a name */
	entries(home_tile, T->sel);
}

static void home_key(int k)
{
	static int col; /* remembers which of the two big tiles we came from */
	if (sel <= H_BT)
		col = sel;
	switch (k) {
	case KEY_NEXT: sel = (sel + 1) % NHOME; break;
	case KEY_PREV: sel = (sel + NHOME - 1) % NHOME; break;
	case KEY_DOWN: sel = sel <= H_BT ? H_NOW : sel == H_NOW ? H_MORE + col * 2 : col; break;
	case KEY_MENU: sel = sel <= H_BT ? H_MORE + col * 2 : sel == H_NOW ? col : H_NOW; break;
	}
}

/* ---------- lists ---------- */

struct item { const struct icon *icon; const char *label, *meta; int busy; const struct theme *swatch; };
enum { SET_SHUFFLE, SET_REPEAT, SET_SLEEP, SET_TONE, SET_LIMIT, SET_STYLE, SET_LIGHT, SET_OFF, SET_IDLE, SET_GUARD, SET_SOUNDS, SET_BATTERY, SET_OWN,
	SET_CARD, SET_COPY, SET_VERSION, SET_RESET, SET_ORIGINAL, SET_USB, NSETTINGS,
	SONG_FAVOURITE = NSETTINGS, SONG_FOLDER, SONG_LYRICS, SONG_DELETE, NROWS }; /* what cannot be undone is the last one */
#include "help.h"
/* Settings opens with five tiles. Each has a few of the rows, in the order above and never more than are in sight. */
enum { G_SOUND = 1, G_SCREEN, G_POWER, G_STORAGE, G_SYSTEM, GROUPS = G_SYSTEM };
static const uint8_t group_of[NSETTINGS] = {
	[SET_SHUFFLE] = G_SOUND, [SET_REPEAT] = G_SOUND, [SET_TONE] = G_SOUND, [SET_LIMIT] = G_SOUND,
	[SET_GUARD] = G_SOUND, [SET_SOUNDS] = G_SOUND,
	[SET_STYLE] = G_SCREEN, [SET_LIGHT] = G_SCREEN, [SET_OFF] = G_SCREEN,
	[SET_SLEEP] = G_POWER, [SET_IDLE] = G_POWER, [SET_BATTERY] = G_POWER,
	[SET_OWN] = G_STORAGE, [SET_CARD] = G_STORAGE, [SET_COPY] = G_STORAGE,
	[SET_VERSION] = G_SYSTEM, [SET_RESET] = G_SYSTEM, [SET_ORIGINAL] = G_SYSTEM, [SET_USB] = G_SYSTEM };
struct tile { const struct icon *icon; const char *name; };
static const struct tile group_tile[GROUPS] = { { &i_sound, "Sound" }, { &i_screen, "Screen" }, { &i_battery, "Power" },
	{ &i_card, "Storage" }, { &i_tools, "System" } };
static int group; /* the one on show; 0 = the tiles */
static int sleep_i; /* minutes / 15, 3 = 60 */
static uint32_t sleep_t;
static int unsaved; /* changed settings, for when nothing moves: a card may take its time */
/* The question (app_ask() in app.h) and where it was asked. The first two only lead out of this system */
enum { ASK_TAPE = -1, ASK_ORIGINAL, ASK_USB, ASK_RESET, ASK_FORGET, ASK_SONG, ASK_APP };
static const struct quest { const struct icon *sign; const char *name, *line, *keep, *deed; } *quest;
static int ask, asked_on, asked_sel;
static int can_go, doomed; /* the song that plays can be deleted; and it will be */
static const char *const repeat_name[NREPEAT] = { "Off", "All", "One" };
static const struct icon *const repeat_icon[NREPEAT] = { &s_once, &s_repeat, &s_repeat1 };
static const char *const off_name[NSCROFF] = { "No", "15 s", "30 s", "60 s" };
static const uint8_t off_secs[NSCROFF] = { 0, 15, 30, 60 };
static const char *const idle_name[NIDLE] = { "30 min", "60 min", "No", "10 min" };
static const uint8_t idle_mins[NIDLE] = { 30, 60, 0, 10 };

static int bt_ready(void) { return bt_state >= BT_IDLE && bt_state <= BT_CONNECTED; }

static uint32_t sleep_left(void) /* ms */
{
	uint32_t all = (sleep_i == 3 ? 60u : (uint32_t)sleep_i * 15u) * 60000u, gone = clock_ms() - sleep_t;
	return gone < all ? all - gone : 0;
}

const char *sleep_word(char *b)
{
	if (!sleep_i)
		return "Off";
	num_str(b, (sleep_left() + 59999) / 60000);
	strcpy(b + strlen(b), " min");
	return b;
}

/* which setting is in row i of the list on show. The song's menu begins with the first ones; then comes what is only there, and not
 * all of it for every song. */
static MORE int setting(int i)
{
	int s = i;
	if (screen == S_SETTINGS)
		for (s = 0; group_of[s] != group || i--; s++)
			;
	else if (i > SET_TONE)
		for (s = SONG_FAVOURITE, i -= SET_TONE + 1; (s == SONG_LYRICS && !lyrics) || (s == SONG_DELETE && !can_go) || i--; s++)
			;
	return s;
}

static MORE int group_size(void)
{
	int n = 0;
	for (int s = 0; s < NSETTINGS; s++)
		n += group_of[s] == group;
	return n;
}

static int list_count(void)
{
	switch (screen) {
	case S_HOME: return NHOME;
	case S_MUSIC: return nent;
	case S_BT: return bt_ready() ? bt_ndev + 2 : 1; /* switch, devices, search */
	case S_DEV:
	case S_ASK:
	case S_OUT: return 2;
	case S_SONG: return SET_TONE + 3 + lyrics + can_go;
	case S_STYLE: return ui_nthemes();
	case S_APP:
	case S_RADIO: return 0;
	case S_MORE: return APPS + 1; /* with the gap */
	default: return group ? group_size() : GROUPS;
	}
}

static const struct icon *const sign[KINDS] = { &i_music, &i_photo, &i_video, &i_book };

static int grid_on(void) { return screen == S_MUSIC && grid == AS_TILES; }
static int alone(void) { return grid_on() && ntiles == 1; } /* the only folder: it has the whole display, or leaves a little for the bar */
static int menu_on(void) { return screen == S_MORE || (screen == S_SETTINGS && !group); }
static int tiled(void) { return grid_on() || menu_on(); }
static int in_twos(void) { return menu_on() || (grid_on() && ntiles > 2); } /* two in a row */
/* nothing is there: beside the bar in Music, and beside the first tile in More, which are as wide as the display */
static int gap(int i) { return grid_on() ? ent_kind(i) == K_GAP : screen == S_MORE && i == 1; }
static int in_sight(void) { return grid_on() ? CSLOTS : screen == S_HOME ? NHOME : ROWS - (screen == S_SONG); } /* so many entries at a time */

/* A card went in or out since the list was read, and it may show something of it. */
static int outdated(void) { return folder_seen != store_rev && (at_top() || loose || store_of(cwd) == CARD); }
/* the list that has made room for a program; its card may have gone meanwhile */
static int folder_again(void) { return outdated() ? folder_top() : folder_read(); }

/* entry i of the folder or playlist on show is the song that plays */
static int is_playing(int i)
{
	int listed = loose == LISTED;
	return playing && !browse && ent_kind(i) == K_SONG && same_name(ent_name(i), play_name)
		&& same_name(ent_dir(i), listed ? play_list : play_dir) && (!listed || ent_number(i) == np_idx);
}

/* what entry i is: its small sign, in front of a row or in its tile */
static const struct icon *small_sign(int i)
{
	static const struct icon *const of_kind[KINDS] = { &s_note, &s_photo, &s_video, &s_book };
	int kind = ent_kind(i);
	if (kind == K_LIST)
		return strcmp(ent_name(i), "Favorites") ? &s_list : &s_heart;
	return kind == K_REC ? &s_mic : kind == K_FIND ? &s_find : of_kind[browse];
}

static const char *on_off(int on) { return on ? "On" : "Off"; }
static const char *bt_switch(void) { return bt_state == BT_ERROR ? "Error" : bt_state == BT_STARTING ? "" : on_off(bt_state != BT_OFF); }

/* its size, or why it is not there */
static void store_word(int store, char *buf)
{
	if (HAS(store)) {
		uint32_t mb = disk_mb(store);
		int small = mb < 950; /* "0.2 GB", not "0 GB" */
		if (small)
			strcpy(buf, "0.");
		num_str(buf + 2 * small, small ? (mb + 50) / 100 : (mb + 500) / 1000);
		strcpy(buf + strlen(buf), " GB");
	} else {
		strcpy(buf, store == CARD && card_bad ? "Error" : "None");
		if (store == OWN && nand_state) { /* which check refused it (nand.c) */
			strcpy(buf, "Error ");
			num_str(buf + 6, (uint32_t)nand_state);
		}
	}
}

/* What stands where the cover of a song would be: a recording has its sign from the Recorder */
static MORE const struct icon *song_sign(const char *dir, const char *name)
{
	return !is_rec(dir) ? &i_music : memcmp(name, "MEMO", 4) ? &i_radio : &i_mic;
}
static MORE const struct icon *np_sign(void) { return song_sign(play_dir, play_name); }

static void list_item(int i, struct item *it, char *buf)
{
	it->icon = 0;
	it->swatch = 0;
	it->meta = "";
	it->busy = 0;
	switch (screen) {
	case S_MUSIC:
		it->label = ent_name(i);
		if (ent_kind(i) != K_SONG) {
			it->icon = ent_kind(i) == K_DIR ? &s_folder : small_sign(i);
			break;
		}
		row_name(buf, NAME, it->label);
		it->label = buf;
		if (live && is_playing(i))
			it->icon = np_paused ? &s_pause : &s_play;
		break;
	case S_BT:
		if (i == 0) {
			it->label = "Bluetooth";
			it->meta = bt_switch();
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
		it->icon = i ? &s_bin : &s_bt;
		it->label = i ? "Remove it" : dev == bt_cur && bt_state == BT_CONNECTED ? "Disconnect" : "Connect";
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
		it->icon = !i ? &s_back : ask < ASK_RESET ? &s_check : &s_bin;
		it->label = i ? quest->deed : quest->keep;
		break;
	case S_MORE: {
		static const struct tile row[APPS] = { [APP_PHOTOS] = { &i_photo, "Photos" },
			[APP_VIDEOS] = { &i_video, "Videos" }, [APP_BOOKS] = { &i_book, "Books" }, [APP_RECORDER] = { &i_mic, "Recorder" },
			[APP_CLOCK] = { &i_clock, "Clock" }, [APP_TONE] = { &i_tone, "Equalizer" }, [APP_LIBRARY] = { &i_find, "Find music" },
			[APP_FILES] = { &i_folder, "Files" }, [APP_STEPS] = { &i_steps, "Steps" } };
		i -= i > 0;
		it->icon = row[i].icon;
		it->label = row[i].name;
		break;
	}
	default: {
		if (menu_on()) {
			it->icon = group_tile[i].icon;
			it->label = group_tile[i].name;
			break;
		}
		i = setting(i);
		static const struct tile row[NROWS] = {
			[SET_SHUFFLE] = { &s_order, "Shuffle" }, [SET_REPEAT] = { &s_once, "Repeat" }, [SET_SLEEP] = { &s_moon, "Sleep" },
			[SET_TONE] = { &s_tone, "Equalizer" }, [SET_LIMIT] = { &s_limit, "Vol. limit" },
			[SET_LIGHT] = { &s_sun, "Brightness" }, [SET_OFF] = { &s_screen, "Screen off" }, [SET_IDLE] = { &s_power, "Auto off" },
			[SET_STYLE] = { &s_theme, "Style" },
			[SET_GUARD] = { &s_pause, "Auto pause" }, [SET_SOUNDS] = { &s_vol, "Chimes" }, [SET_BATTERY] = { &s_bolt, "Battery" }, [SET_OWN] = { &s_card, "Built-in" },
			[SET_CARD] = { &s_card, "SD card" }, [SET_COPY] = { &s_folder, "Copy files" }, [SET_VERSION] = { &s_info, "Version" },
			[SET_RESET] = { &s_undo, "Reset settings" }, [SET_ORIGINAL] = { &s_player, "Original system" }, [SET_USB] = { &s_usb, "USB recovery" },
			[SONG_FOLDER] = { &s_folder, "Show in folder" }, [SONG_LYRICS] = { &s_lyrics, "Lyrics" }, [SONG_DELETE] = { &s_bin, "Delete song" },
			[SONG_FAVOURITE] = { &s_heart0, "Favorite" } };
		it->icon = i == SET_SHUFFLE && set.shuffle ? &s_shuffle : i == SET_REPEAT ? repeat_icon[set.repeat] : row[i].icon;
		it->label = row[i].name;
		it->meta = buf;
		buf[0] = 0;
		switch (i) {
		case SET_SHUFFLE: it->meta = on_off(set.shuffle); break;
		case SET_REPEAT: it->meta = repeat_name[set.repeat]; break;
		case SET_SLEEP: it->meta = sleep_word(buf); break;
		case SET_TONE:
			it->meta = tone_name[set.tone];
			if (g_width(&f_body, it->meta) > 31) /* there is no room for both */
				it->label = "EQ";
			break;
		case SET_LIMIT:
			if (set.limit)
				num_str(buf, limits[set.limit]);
			else
				it->meta = on_off(0);
			break;
		case SET_LIGHT: num_str(buf, set.backlight); break;
		case SET_OFF: it->meta = off_name[set.screen_off]; break;
		case SET_IDLE: it->meta = idle_name[set.idle_off]; break;
		case SET_STYLE: it->meta = T->name; break;
		case SET_GUARD: it->meta = on_off(jack_guard); break;
		case SET_SOUNDS: it->meta = on_off(!set.chime_off); break;
		case SET_BATTERY:
			if (battery_now >= 10) {
				it->meta = "Full";
				break;
			}
			if (battery_now & 1)
				it->label = "Charging";
			num_str(buf, (uint32_t)(battery_now >> 1) * 20);
			strcpy(buf + strlen(buf), "%");
			break;
		case SET_OWN:
		case SET_CARD:
			store_word(i == SET_OWN ? OWN : CARD, buf);
			break;
		case SET_VERSION: it->meta = VERSION; break;
		case SONG_LYRICS: it->meta = on_off(!lyrics_off); break;
		case SONG_DELETE:
			if (np_sign() != &i_music)
				it->label = np_sign() == &i_mic ? "Delete memo" : "Delete it";
			break;
		case SONG_FAVOURITE:
			it->meta = favourite ? "" : "No";
			if (favourite > 0) {
				it->meta = "Yes";
				it->icon = &s_heart;
			}
			break;
		}
	}
	}
}

/* where the label of row i ends: value, dots or colors follow */
static int label_w(const struct item *it)
{
	int mw = it->busy ? (it->icon ? 0 : 16) : it->swatch ? 24 : g_width(&f_body, it->meta);
	return (mw ? 113 - mw : 121) - (it->icon || screen == S_STYLE ? 27 : 11);
}

/* These lists tell in the room below them what the chosen row does. That of Sound has none, and needs no words */
static int explained(void) { return (screen == S_SETTINGS && group > G_SOUND) || screen == S_DEV || screen == S_BT; }
static int below(void)
{
	const struct bt_dev *d = screen == S_BT && sel && sel <= bt_ndev ? &bt_devs[sel - 1] : 0;
	int there = bt_state == BT_CONNECTED && (d ? sel - 1 : dev) == bt_cur;
	if (screen == S_SETTINGS)
		return setting(sel) == SET_BATTERY && battery_now & 1 ? battery_now > 10 ? SAY_CHARGED : SAY_CHARGES : setting(sel);
	if (screen == S_DEV)
		return sel ? SAY_FORGET : there ? SAY_LEAVE : SAY_CONNECT;
	if (!bt_ready())
		return bt_state == BT_OFF ? SAY_BT_OFF : bt_state == BT_ERROR ? SAY_BT_ERROR : SAY_BT_WAIT;
	if (bt_state == BT_CONNECTING && !bt_retry)
		return SAY_BT_TRIES;
	if (d)
		return there ? on_air ? SAY_BT_RADIO : playing ? SAY_BT_PLAYS : SAY_BT_THERE : bt_retry && d->name == bt_awaited() ? SAY_BT_LOST : (bt_failed == sel ? SAY_BT_FAILED : SAY_BT_NEW) + d->paired;
	if (bt_ndev)
		return sel ? SAY_BT_MORE : SAY_BT_SWITCH;
	return bt_state == BT_SCANNING || bt_auto_scan ? SAY_BT_SEARCH : SAY_BT_NOTHING;
}
/* What Play does there, where the row alone does not tell */
static const char *leads_to(int what)
{
	switch (what) {
	case SAY_BT_OFF: return "Switch on";
	case SAY_BT_NEW:
	case SAY_BT_KNOWN: return "Connect";
	case SAY_BT_ERROR:
	case SAY_BT_AWAY: return "Try again";
	case SAY_BT_THERE:
	case SAY_BT_PLAYS: return "Music";
	case SAY_BT_RADIO: return "Radio";
	}
	return 0;
}
static int bt_menu(void) { return screen == S_BT && sel && sel <= bt_ndev && !busy_bt(); } /* Next opens it */

#define SONG_Y 51 /* in "This song" the list begins here, below the song */
void scroll_bar(int at, int sight, int all)
{
	if (all <= sight)
		return;
	int y = screen == S_SONG ? SONG_Y : 21, way = 157 - y, h = way * sight / all < 14 ? 14 : way * sight / all;
	at = at > all - sight ? all - sight : at; /* the last part of a long folder may be shorter than the screen */
	g_rrect(LCD_W - 2, y, 2, way, 1, T->surface);
	g_rrect(LCD_W - 2, y + (way - h) * at / (all - sight), 2, h, 1, T->dim);
}

static void list_row(int i, struct box b, int s)
{
	char buf[NAME];
	struct item it;
	int y = b.y;
	list_item(i, &it, buf);
	uint16_t c = s ? T->sel_text : T->dim;
	if (it.busy || it.swatch) {
		int x = it.icon || screen == S_STYLE ? 27 : 11;
		if (it.icon && it.busy) /* in place of the icon, so that the name keeps its room */
			dots(10, y + 9, s ? T->sel_text : T->accent, g_mix(s ? T->sel : T->bg, c, 6));
		else if (it.icon)
			g_icon(it.icon, 11, y + 4, s ? T->sel_text : T->accent);
		ui_text(&f_body, x, y + 2, label_w(&it), it.label, s ? T->sel_text : T->text, s);
	} else {
		ui_row(y, it.icon, it.label, it.meta, s);
	}
	if (it.busy && !it.icon)
		dots(104, y + 9, c, g_mix(s ? T->sel : T->bg, c, 6));
	else if (it.swatch) { /* a moon in its accent, and in the light, which has the same colour, its shadow */
		if (s)
			g_rrect(103, y + 2, 17, 17, 8, c);
		g_lit(105, y + 4, 13, 13, 6, it.swatch->accent, 0);
	}
}

/* What entry i looks like: its picture, or, until there is one, a large sign: that of a folder has a small one in it. card: with the
 * sign of the card, which stands on the edge of the folder */
static MORE void picture(int i, int x, int y, int size, const struct icon *icon, const struct icon *in_it, int s, int card)
{
	int n = size == COVER ? 60 : i < COVER_BOOK ? 46 : size, there = cover_there(i);
	uint16_t c = s ? T->sel_text : T->accent;
	if (!g_hit(y, size))
		return;
	if (there) {
		cover_draw(i, x, y);
		x += size - 15;
		y += 4;
	} else {
		x += (size - n) / 2;
		y += (size - n) / 2;
		g_floor = s ? 5 : 0; /* its glow would look like dirt in the light */
		g_large(icon, x, y, n, c);
		if (in_it)
			g_large(in_it, x + n / 4, y + n * 5 / 16, n / 2, c);
		g_floor = 0;
		x += n - 15;
		y += n / 4 - 10;
	}
	if (card) {
		if (there)
			g_rrect(x - 2, y - 2, 15, 15, 5, s ? T->sel : T->bg);
		g_icon(&s_card, x, y, c);
	}
}

/* The song that plays, above what can be done with it */
#define SONG_X 57
#define SONG_W 68
static int title_runs; /* it is too wide, and moves, as other names in the middle of a page may: 2 = with the song, as a line of its lyrics */
static MORE void song_head(void)
{
	if (!g_hit(0, SONG_Y))
		return;
	ui_free = 0; /* what is told for a moment has the cover below it */
	title_runs = ui_text(&f_bold, SONG_X, *player_artist ? 18 : 25, SONG_W, np_title(), T->text, 1);
	title_runs |= ui_text(&f_body, SONG_X, 33, SONG_W, player_artist, T->dim, 1);
}

static int cover_top(void);
static const uint8_t short_list[KINDS] = { [MUSIC] = 3, [VIDEOS] = 5 }; /* below so many rows is something about the chosen one */

#define OUT_Y 105 /* whom the sound waits for */
static void scene_list(void)
{
	int n = list_count(), song = cover_top();
	const char *t = screen == S_STYLE ? "Style" : screen == S_SETTINGS ? group_tile[group - 1].name : screen == S_BT ? "Bluetooth"
		: screen == S_DEV ? bt_devs[dev].name : screen == S_OUT ? "Play where?" : screen == S_SONG ? "" : folder_name();
	ui_status(t, T->dim);
	if (screen == S_SONG)
		song_head();
	if (screen == S_MUSIC && !n) {
		int first = at_top(), bad = first && card_bad, what = first && (bad || !other_files) ? SAY_NONE + 2 * (bad ? KINDS : browse) : SAY_INSIDE + 2 * browse;
		ui_page(first ? 52 : 66, bad ? &i_card : sign[browse], say(what), say(what + 1));
		if (first)
			ui_button(0, KEY_Y, &k_play, "Show me how");
	}
	if (screen == S_OUT)
		title_runs = ui_page(OUT_Y - 19, &i_phones, bt_awaited(), on_air ? "The radio waits for it" : APP_ALONE ? "The video waits for it" : "The music waits for it");
	else if (explained()) {
		int what = below(), there = what >= SAY_BT_THERE && what <= SAY_BT_RADIO;
		const char *play = n > 5 ? 0 : leads_to(what); /* beside a long word, and in a long list, "Menu" has no room */
		ui_below(n, n == 1 ? &i_bt : &i_phones, say(what), play, (play ? !there : n > 3) || !bt_menu() || !bt_devs[sel - 1].paired ? 0 : "Menu");
	}
	if (n)
		entries(list_row, T->sel);
	int above = top;
	if (song >= 0) {
		picture(song, cover_at.x, cover_at.y, cover_at.w, song < COVER_FILM ? song_sign(cover_of[0], cover_of[1]) : sign[browse], 0, 0, 0);
		if (song >= COVER_BOOK)
			cover_tell(song);
		else if (song >= COVER_FILM)
			ui_center(142, &f_body, covers_line[0], T->dim);
	}
	if (screen == S_MUSIC) {
		above += win_at;
		n = win_all;
	}
	scroll_bar(above, in_sight(), n);
}

/* ---------- the question ---------- */

static int quest_y; /* its name: in the middle of the room above the answers, however many lines there are */
static void scene_ask(void)
{
	char b[NAME];
	const char *line = (uint32_t)ask < ASK_SONG ? say(SAY_ASK + ask) : "You can't get it back", *own = quest->line;
	const char *name = ask == ASK_FORGET ? bt_devs[dev].name : quest->name;
	if (*own == '\n') { /* it can */
		line = own + 1;
		own = "";
	}
	ui_status("Are you sure?", T->dim);
	if (!name) {
		pretty_name(b, NAME, file_name);
		name = b;
	}
	quest_y = *own || ui_lines(0, line, -1) > 1 ? 52 : 61;
	title_runs = ui_page(quest_y - 19, quest->sign, name, own);
	ui_lines(quest_y + (*own ? 34 : 18), line, T->dim);
	entries(list_row, T->sel);
}

/* ---------- tiles for folders and programs ---------- */

/* where entry i of the screen is: rows, or two tiles in each row; but two folders are one below the other */
static struct box entry(int i)
{
	static const struct box first[] = { { 14, 19, 100, 100 }, { 3, 20, 122, 67 }, { 3, 20, 60, 68 }, { 3, 20, 60, 44 }, { 3, SONG_Y, 122, 20 }, { 3, ROW_Y0, 122, 21 } };
	int at = i - top + (screen == S_ASK) * (ROWS - 2), menu = menu_on(), two = in_twos(), tile = grid_on(); /* the answers are the last rows */
	if (tile && i >= ntiles) { /* the bar is a row of a list: the last one, or behind so many tiles the one that is nearest */
		at = two ? at / 2 * 3 : ROWS - 1;
		tile = two = 0;
	}
	struct box b = first[tile ? ntiles < 3 ? ntiles - 1 : 2 : menu ? 3 : screen == S_SONG ? 4 : 5];
	if (screen == S_HOME)
		return tiles[i].at;
	if (tile && ntiles == 2 && nent > 2)
		b.h = 56;
	b.x = (uint8_t)(b.x + (at & two) * 62);
	b.y = (uint8_t)(b.y + (at >> two) * (b.h + 2));
	if (two && (screen == S_MORE ? !i : !(i & 1) && i == (menu ? GROUPS : ntiles) - 1)) /* this one, or the last of an odd number, has its row for itself */
		b.w = 122;
	return b;
}

/* More and Settings. An entry with a value (the clock) shows it instead of its name, or, if it is wide, as well. */
static MORE void menu_tile(int i, struct box b, int s)
{
	char buf[NAME];
	struct item it;
	list_item(i, &it, buf);
	int both = *it.meta && b.w > 60, mid = b.x + (both ? 91 : b.w / 2);
	const char *name = *it.meta && !both ? it.meta : it.label;
	uint16_t c = s ? T->sel_text : T->text;
	sign_at(it.icon, (both ? b.x + 30 : mid) - it.icon->w / 2, b.y + (both ? 22 : 16) - it.icon->h / 2, s);
	if (both)
		g_text(&f_bold, mid - g_width(&f_bold, it.meta) / 2, b.y + 7, it.meta, c);
	g_text(&f_body, mid - g_width(&f_body, name) / 2, b.y + 28, name, both && !s ? T->dim : c);
}

static MORE void scene_tiles(void)
{
	int n = list_count();
	ui_status(screen == S_MORE ? "More" : "Settings", T->dim);
	entries(menu_tile, T->sel);
	scroll_bar(top / 2, in_sight() / 2, (n + 1) / 2);
}

/* A name beside its picture, in as many lines as there is room for in its tile, up to four: they end at a space or a hyphen, or, if a word
 * is longer than that, wherever they are full. If one is left, it tells how much is in the folder. Returns where the last line of the name is
 * if even that is too long, and then it can run; or 0 */
#define BESIDE 59
static MORE int name_beside(int e, struct box b, int s)
{
	char line[3][72];
	const char *name = ent_name(e), *row[4];
	int n = 0, most = b.h / 16 - 1, all, runs = 0, y;
	for (; n < most && g_width(&f_body, name) > BESIDE_W; n++) {
		char *to = line[n];
		int i = 0, cut = 0, full = 0;
		while (i < 64 && name[i]) {
			const char *next = name + i;
			g_next(&next);
			i = (int)(next - name);
			memcpy(to, name, (size_t)i);
			to[i] = 0;
			if (to[i - 1] != ' ' && g_width(&f_body, to) > BESIDE_W)
				break;
			full = i;
			if (strchr(" -_", to[i - 1]))
				cut = i;
		}
		i = cut ? cut : full;
		to[i - (to[i - 1] == ' ')] = 0;
		name += i;
		row[n] = to;
	}
	row[n] = name;
	all = n + 1;
	if (n < most && has_cover(e))
		row[all++] = covers_line[e % CSLOTS];
	y = b.y + b.h / 2 - 8 * all;
	for (int i = 0; i < all; i++, y += 16)
		if (ui_text(&f_body, b.x + BESIDE, y, BESIDE_W, row[i], s ? T->sel_text : i > n ? T->dim : T->text, i == n && e == sel) && i == n)
			runs = y;
	return runs;
}

static MORE void grid_tile(int i, struct box b, int s)
{
	int one = alone(), wide = !one && b.w > 60, kind = ent_kind(i), runs;
	uint16_t c = s ? T->sel_text : T->text;
	const char *name = ent_name(i);
	if (i >= ntiles) { /* the bar */
		list_row(i, b, s);
		return;
	}
	picture(i, b.x + (one ? 2 : 6), b.y + (one ? 2 : wide ? (b.h - COVER / 2) / 2 : 4), one ? COVER : COVER / 2, kind == K_LOOSE ? sign[browse] : &i_folder,
		kind == K_LOOSE ? 0 : small_sign(i), s,
		stores == (1 << STORES) - 1 && kind < K_LOOSE && store_of(ent_dir(i)) == CARD); /* which of the two it is on */
	if (wide) {
		runs = name_beside(i, b, s);
	} else {
		const struct font *f = one ? &f_bold : &f_body;
		int w = g_width(f, name), room = one ? 118 : 60 - 6 * s, y = b.y + (one ? 100 : 52); /* the light has round corners */
#ifdef SIM
		sim_must(kind < K_LOOSE || w <= room, "a name of our own is too wide for its tile");
#endif
		w = w < room ? w : room;
		runs = ui_text(f, b.x + b.w / 2 - w / 2, y, room, name, one ? T->text : c, i == sel) ? y : 0;
		if (one && nent == 1)
			ui_center(139, &f_body, covers_line[0], T->dim);
	}
	if (i == sel)
		ui_runs = runs;
}

static void scene_grid(void)
{
	ui_status(folder_name(), T->dim);
	if (ntiles > 2 && nent > ntiles && top + 2 == nent - 1) /* there is room beneath the bar */
		ui_lines(118, "All songs by artist, album or name", T->dim);
	entries(grid_tile, T->sel);
	scroll_bar(top / 2, CSLOTS / 2, (nent + 1) / 2);
}

/* ---------- now playing ---------- */

static void viz_begin(void)
{
	if (np_open)
		viz_frame(np_bar, np_fill * 256 / (LCD_W - 16), np_paused);
	else if (screen == S_RADIO) { /* the planet's orbit is the dial */
		const struct region *r = &regions[set.region];
		viz_frame(np_bar, radio_khz ? (int)(radio_khz / FM_STEP - r->low) * 256 / (r->high - r->low) : 0, air_paused);
	}
}

void air_moon(void)
{
	uint16_t *p;
	for (int y = g_y0 > VIZ_TOP ? g_y0 : VIZ_TOP; y < VIZ_END && (p = g_line(y)); y++)
		viz_row(y, p);
}

/* The title of the song and the name of its artist, if they are too long. Only one of them moves: when it has run through, it is the other's turn */
static struct run {
	int at, end; /* so many steps so far, and in all, or 0: it does not run */
} np_run[2];
static int np_turn;
static uint8_t np_told; /* what M is for: once after switching on, before the first of these names */

static void np_text(struct run *r, const struct font *f, int x, int y, int w, const char *s, uint16_t c)
{
	int was = ui_scroll;
	ui_scroll = np_paused ? 0 : r->at;
	r->end = ui_text(f, x, y, w, s, c, 1) && !np_paused ? UI_REST + g_width(f, s) + 24 : 0;
	ui_scroll = was;
}

#define TITLE_Y 124 /* with the accents of its capital letters */
static void big_title(void)
{
	const char *sung = lyrics_now(), *s = sung ? sung : np_title(); /* a line of the song takes the place of the title */
	const struct font *f = sung ? &f_body : &f_bold;
	int more = g_width(f, s) - (LCD_W - 12), x = 6 - (more < 0 ? more / 2 : 0);
	title_runs = sung && more > 0 ? 2 : 0;
	if (title_runs && !ui_scroll)
		ui_scroll = UI_REST + lyrics_moved(more);
	np_run[0].end = 0;
	if (sung)
		ui_text(f, x, 126, LCD_W - 12, s, T->text, 1);
	else
		np_text(&np_run[0], f, x, 126, LCD_W - 12, s, T->text);
}

static void scene_playing(void)
{
	char a[24], b[16];
	air_moon();
	int end = g_hit(0, HDR_H) ? ui_status(0, T->dim) : 0;
	if (end) {
		g_icon(set.shuffle ? &s_shuffle : &s_order, 5, 4, set.shuffle ? T->accent : T->dim);
		g_icon(repeat_icon[set.repeat], 19, 4, set.repeat ? T->accent : T->dim);
		num_str(b, (uint32_t)np_total);
		for (int form = 0; form < 3; form++) { /* "1 / 9", or closer, or the number alone: what there is room for */
			num_str(a, (uint32_t)(np_idx < 0 ? 0 : np_idx) + 1);
			if (form < 2) {
				strcpy(a + strlen(a), form ? "/" : " / ");
				strcpy(a + strlen(a), b);
			}
			if (g_width(&f_body, a) <= end - NP_COUNT)
				break;
		}
		np_run[1].end = 0;
		if (ui_says) /* the order of play and the battery stay in sight */
			g_text(&f_body, NP_COUNT + 2, 2, ui_says, T->text);
		else if (np_told && np_sec >= NP_WHICH && *player_artist && end > NP_COUNT + 44)
			np_text(&np_run[1], &f_body, NP_COUNT, 2, end - NP_COUNT, player_artist, T->dim);
		else
			ui_text(&f_body, NP_COUNT, 2, end - NP_COUNT, a, T->dim, 0);
	}
	if (!g_hit(TITLE_Y, LCD_H - TITLE_Y))
		return;
	big_title();
	if (!g_hit(144, 16))
		return;
	time_str(a, player_secs);
	time_str(b, player_total_secs);
	uint32_t longest = player_total_secs > player_secs ? player_total_secs : player_secs;
	int x = longest < 360000 ? 5 : 2;
	g_text(&f_body, x, 144, a, T->dim);
	if (player_total_secs) /* only once it is known */
		g_text(&f_body, LCD_W - x - g_width(&f_body, b), 144, b, T->dim);
	g_icon(np_paused ? &s_play : &s_pause, 58, 146, T->text);
	if (longest < 3600) { /* times with an hour need the room */
		g_icon(&s_prev, 40, 146, T->accent);
		g_icon(&s_next, 76, 146, T->accent);
	}
}

/* ---------- one scene for everything ---------- */

static void scene(void)
{
	style_backdrop(!np_open && (screen == S_HOME || menu_on()), moving() || screen == S_STYLE ? WALL : CALM); /* Style shows the built-in one: the card's looks the same in all colours */
	ui_says = away_word();
	if (np_open)
		scene_playing();
	else if (screen == S_HOME)
		scene_home();
	else if (grid_on())
		scene_grid();
	else if (menu_on())
		scene_tiles();
	else if (screen == S_ASK)
		scene_ask();
	else if (app_shows())
		app->scene();
	else
		scene_list();
	if (away_shown() > 1 && !ui_told())
		dots(85, 9, T->accent, own_page() ? T->accent : g_mix(T->bg, T->accent, 6)); /* they stand still there: bt_tick() */
	ui_says = 0; /* not in what is drawn elsewhere: the recorder, the power menu */
	overlay();
}

static void draw_box(int x, int y, int w, int h)
{
	int was = have_wall;
	if (dark || screen == S_REC)
		return;
	if (screen == S_APP && app_full) {
		app->scene();
		return;
	}
	gfx_box(scene, x, y, w, h);
	if (was != have_wall) /* it could not be read any more: the built-in one everywhere */
		gfx_box(scene, 0, 0, LCD_W, LCD_H);
}

/* The devices can go at any moment, during anything that lets the sound go on */
static HICODE void bt_list(void)
{
	if ((screen == S_DEV || (screen == S_ASK && ask == ASK_FORGET)) && dev >= bt_ndev)
		screen = S_BT;
	if ((screen == S_BT || screen == S_STYLE) && sel >= list_count()) /* the card's own style goes with it */
		sel = list_count() - 1;
	if (screen == S_BT && top > sel)
		top = sel;
}

static void draw(int y, int h)
{
	if (h == LCD_H) { /* there may be no such row any more */
		ui_runs = 0;
		now_bar = bar_now();
	}
	bt_list();
	draw_box(0, y, LCD_W, h);
}

/* Whose covers are to be seen: the tiles from this entry on; or a song, which is the one that plays, or the one chosen in a list so short that
 * there is room below it, or a film there; or the book of which something is told there. -1 = there is nothing to look for, or a program has
 * their memory */
static MORE int cover_top(void)
{
	static const struct box room[] = { { 16, 55, 96, 96 }, { 40, 90, 48, 48 }, { 40, 102, 48, 48 }, /* below so many songs, */
		{ 16, 47, 96, 96 }, { 28, 70, 72, 72 }, { 40, 92, 48, 48 }, { 0, LCD_H, 48, 0 }, { 0, LCD_H, 48, 0 }, /* films, */
		{ 28, 45, 72, 72 }, { 36, 65, 56, 56 }, { 48, 88, 32, 32 }, { 0, LCD_H, 0, 0 } };      /* and the sign below so many books */
	if (np_open || app)
		return -1;
	if (grid_on())
		return top;
	cover_of[0] = play_dir;
	cover_of[1] = play_name;
	cover_at = (struct box){ 3, 1, COVER / 2, COVER / 2 };
	if (screen == S_SONG)
		return COVER_SONG;
	if (screen != S_MUSIC)
		return -1;
	int n = nent - 1;
	if (browse == BOOKS && (unsigned)n < 4) {
		cover_at = room[n + 8];
		return COVER_BOOK + sel;
	}
	if (nent > short_list[browse] || sel >= nent || loose == LISTED || ent_kind(sel) != K_SONG)
		return -1;
	cover_of[0] = ent_dir(sel);
	cover_of[1] = ent_name(sel);
	cover_at = room[n + (browse ? 3 : 0)];
	return browse ? COVER_FILM + 4 * sel : n ? COVER_SONG : COVER_LARGE;
}

/* Now playing opens over these programs, and Back leads to them again */
static int beside(void) { return (1u << APP_RECORDER | 1u << APP_LIBRARY | 1u << APP_FILES) >> app_now & 1; }

/* The Library has something to do there. What nobody waits for is done in the dark, or while nothing moves; and in the menu of the song the
 * cover needs the room. */
static int to_work(void) { return app_works && app_now == APP_LIBRARY && (dark || (np_open && (np_paused || app_works > 1))); }

/* A program is in memory as long as it is on show, or has something to do. Under Now playing its code makes room for the wallpaper and the
 * cover. 0 = it was to be seen, but could not be read, and is closed. */
static void app_end(const char *why);
static MORE int in_place(void)
{
	int seen = screen == S_APP && !np_open;
	if (app_under && (seen || to_work())) {
		app_again(app_now, seen);
	} else if (!seen && app && (app_under || (np_open && beside()))) {
		jump_on = 0; /* its text is the program's */
		app_aside();
	}
	if (!seen || app)
		return 1;
	app_end("Can't open: try again");
	return 0;
}

static void draw_screen(void)
{
	bt_list();
	if (!in_place())
		return;
	if (screen != S_APP) /* Style shows the colours of its row, all else those that were chosen (Books has some of its own) */
		ui_show(screen == S_STYLE ? sel : theme_idx);
	under_way();
	viz_begin();
	covers_look(cover_top());
	draw(0, LCD_H);
}

static void draw_lit(struct box b) { draw_box(b.x - GLOW, b.y - GLOW, b.w + 2 * GLOW, b.h + 2 * GLOW); }

/* The highlight moves on. Where its old place and the new one are close to each other, both are drawn in one piece, or there would be
 * two halves of it for a moment. Otherwise the new one comes first, so that it is in sight at any moment. */
static MORE void slide_step(void)
{
	struct box was = shown, is;
#ifdef SIM
	sim_must(!moving() && screen != S_APP, "a highlight moves where there is none");
#endif
	under_way();
	is = mark();
	int x = is.x < was.x ? is.x : was.x, w = (is.x + is.w > was.x + was.w ? is.x + is.w : was.x + was.w) - x;
	int y = is.y < was.y ? is.y : was.y, h = (is.y + is.h > was.y + was.h ? is.y + is.h : was.y + was.h) - y;
	if (w * h < is.w * is.h + was.w * was.h + 2000) {
		draw_lit((struct box){ (uint8_t)x, (uint8_t)y, (uint8_t)w, (uint8_t)h });
	} else {
		draw_lit(is);
		draw_lit(was);
	}
}

/* The line in "Now playing" goes on: only that is drawn, or all of the tile when the line comes or goes */
static void bar_step(void)
{
	int was = now_bar;
	if (screen != S_HOME || (now_bar = bar_now()) == was)
		return;
	if (was < 0 || now_bar < 0)
		draw(tiles[H_NOW].at.y, tiles[H_NOW].at.h);
	else
		draw_box(NOW_X, BAR_Y, BAR_W, 2);
}

static void title_line(void)
{
	if (screen == S_REC)
		recapp_title();
	else
		draw(0, HDR_H);
}

static void show_toast(const char *s)
{
#ifdef SIM
	sim_must(g_width(&f_body, s) <= LCD_W - 8, s);
#endif
	strncpy(toast, s, sizeof(toast) - 1);
	toast_t = clock_ms();
	vol_on = 0;
	title_line();
}
void recapp_message(void) { overlay(); }

static void message_tick(uint32_t now)
{
	if ((vol_on && now - vol_t > 1500) || (toast[0] && now - toast_t > 2000)) {
		vol_on = 0;
		toast[0] = 0;
		title_line();
	}
}

/* how a recording of the radio ended */
static void tape_told(void)
{
	if (tape_news[0] && !dark) {
		show_toast(tape_news);
		tape_news[0] = 0;
	}
}

static void show_volume(void)
{
	toast[0] = 0;
	vol_on = 1;
	vol_t = clock_ms();
	draw(0, HDR_H);
}

void volume_step(int d)
{
	vol += d;
	vol = vol < 0 ? 0 : vol > VOLMAX ? VOLMAX : vol;
	if (bt_state != BT_CONNECTED)
		set.vol = vol;
	apply_volume();
	show_volume();
}

/* ---------- Bluetooth events ---------- */

static uint32_t wake_t; /* the screen was last needed */
uint32_t hand_t;        /* a button was last pressed */
static uint32_t used_t; /* ..or anything else went on that forbids switching off */
static int dim_to = -1; /* the backlight is on its way down to off */
static int lamp;        /* it is still to go on: a key in the dark does first to the sound what it is for */
static int req, stop_req, open_air, open_app; /* what to do once the player returns. open_app: which, + 1 */
int cut_song;            /* ..which had to end for a program, and may go on after it; 2 = it was the radio */
static int bt_auto_sel;  /* move the highlight to: 1 = a known device, 2 = the first new one */
static int bt_resume;    /* the pause came from losing the headphones: go on when they are back */
static int remote;       /* the injected key is meant for the player, whatever the screen shows */
static int remote_next;  /* ..and this one is still to be injected */
static uint32_t save_t;  /* a playing song's place was last saved */
static int from_screen, from_sel, from_top; /* what lies under a choice opened over Now playing */

/* Now and then saving to the built-in storage takes up to ten seconds (nand.h): that waits until nobody looks or listens, see store_tick(). And of a
 * song of more than 100 KB a second there may be no more than the next tenth of a second in memory: FLAC has one channel after the other,
 * and between two of its blocks nothing can be made ready while a slow card writes. That would be heard, so the file waits for the end of the
 * song. Nor may anything come between the work of Files: its note of what changes has no room for that. Switching off writes it in any case. */
int save_later(void)
{
	uint32_t needs = np_paused ? 0 : player_needs();
	return app_busy || needs > 100000 || nand_due();
}

static void follow(void);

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
	sel = screen == S_MUSIC && !nent ? folder_again() : from_sel; /* card_start() needed its place */
	top = from_top;
	if (screen != S_HOME && sel >= list_count()) /* the list may have become shorter */
		sel = top = 0;
	if (screen != S_HOME)
		follow();
	np_open = playing;
	ui_scroll = 0;
	draw_screen();
}

static int known_row(void)
{
	for (int i = 0; i < bt_ndev; i++)
		if (bt_sum(bt_devs[i].addr) == bt_mark)
			return i + 1;
	return bt_ndev ? 1 : 0;
}

static void light_up(void)
{
	wake_t = clock_ms();
	int was = dark;
	dark = lamp = 0;
	if (was) {
		lcd_sleep(0); /* the picture is drawn in the time that the panel needs */
		redraw();
	}
	if (was || dim_to >= 0)
		backlight_on(set.backlight);
	dim_to = -1;
}

/* that of headphones with their own */
static int heard_volume(void) { return (bt_vol * VOLMAX + 63) / 127; }

static void bt_events(void)
{
	int e, next, news = 0;
	while ((e = bt_event()) != BTE_NONE) {
		switch (e) {
		case BTE_CONNECTED:
		case BTE_BACK:
			news = 1; /* perhaps others than before */
			bt_failed = 0;
			if (bt_state != BT_CONNECTED) /* gone again already */
				break;
			apply_volume();
			if (screen == S_OUT)
				over_close();
			show_toast("Connected");
			if (e == BTE_BACK && bt_resume && (np_paused || air_paused || APP_ALONE))
				remote_next = KEY_PLAY;
			bt_resume = 0;
			break;
		case BTE_LOST:
		case BTE_OFF:
		case BTE_MOVED:
			remote_next = 0;
			vol = set.vol;
			apply_volume();
			if (e == BTE_LOST)
				light_up();
			if (e != BTE_MOVED && !forgot)
				show_toast(e == BTE_LOST ? "Connection lost" : "Disconnected");
			forgot = 0;
			break;
		case BTE_FAILED:
			bt_failed = bt_failed < 0 ? -bt_failed : known_row(); /* by hand, or by itself */
			show_toast("Couldn't connect");
			break;
		case BTE_GIVEUP:
			if (!playing && !on_air && !(APP_ALONE && bt_resume)) { /* nothing is waiting for them */
				bt_away = BTA_LAST;
				break;
			}
			light_up();
			if ((np_open && np_paused) || (screen == S_RADIO && air_paused) || (app_shows() && app->alone && bt_resume))
				over_open(S_OUT);
			break;
		case BTE_VOLUME:
			if (bt_state == BT_CONNECTED && (vol = heard_volume()) <= limits[set.limit])
				show_volume();
			break;
		}
	}
	/* Whoever switches the player off now wants to hear with them the next time, too: then they are looked for at the start. Those that
	 * were sent away by hand are not. */
	next = bt_state == BT_CONNECTED || bt_away;
	if (news || set.bt_auto != next) {
		set.bt_auto = (uint8_t)next;
		settings_save();
	}
}

/* Headphones can be made louder on themselves as well, or come louder than the limit allows: then they are told to go down. */
static MORE void bt_limit(void)
{
	static uint32_t t;
	static int again, last;
	uint32_t now = clock_ms();
	if (bt_state != BT_CONNECTED || !bt_abs)
		coarse = again = 0;
	else if (heard_volume() > limits[set.limit]) {
		if (now - t < 700) {
			again |= now - t < 300; /* nobody has pressed anything so soon: they have taken the next step above */
			return;
		}
		if (again && coarse == 5 && bt_vol == last) /* they do not listen */
			return;
		coarse += again && coarse < 5;
		again = 0;
		t = now;
		last = bt_vol;
		apply_volume();
		show_volume();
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
			vol = heard_volume();
			if (!vol) { /* connected but mute would look broken; the original system does the same */
				vol = set.vol;
				apply_volume();
			}
			if (vol_on)
				draw(0, HDR_H);
		}
	}
	bt_limit();
	if (k)
		remote_next = k;
	if (remote_next && !key_inject) {
		if (ringing)
			key_inject = (uint32_t)remote_next;
		else if (playing || on_air || (app_shows() && app->alone))
			key_inject = (uint32_t)(remote = remote_next);
		else if (remote_next == KEY_PLAY && screen != S_ASK && play_name[0] && HAS(store_of(play_dir)) && !req)
			app_song(1);
		remote_next = 0;
	}
	if (bt_auto_scan == 1 && bt_state == BT_IDLE && bt_idle_ms() > 600) { /* switched on, nothing known */
		bt_auto_scan = 0;
		if (!bt_ndev && screen == S_BT) {
			bt_auto_sel = 2;
			sel = 1; /* what is found first will be there */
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
	int waiting = away_shown() == 2 && !own_page(); /* a picture that is being made would begin again each time */
	if (bt_rev != seen || (now - spin > 300 && (waiting || (busy_bt() && screen == S_BT && !np_open)))) {
		int list = bt_rev != seen;
		seen = bt_rev;
		spin = now;
		if (moving())
			draw(0, HDR_H);
		else if (screen == S_BT || (list && (screen == S_HOME || screen == S_SETTINGS || screen == S_OUT || screen == S_DEV)))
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

static void np_step(void)
{
	struct run *r = &np_run[np_turn];
	int was = r->at;
	if (!np_told && np_sec >= NP_WHICH && !ui_told()) { /* nothing else on this page says that there is a menu */
		np_told = 1;
		if (have_vol())
			show_toast("\ue004 Menu");
		else
			title_line();
	}
	if (title_runs) { /* a line of the song: its place is found anew */
		ui_scroll = 0;
		draw(TITLE_Y, 20);
	}
	if (title_runs + ui_told() && was == UI_REST) /* that line moves, or a message hides the name */
		return;
	r->at = was < r->end ? was + 1 : 0;
	if (was > UI_REST)
		draw(np_turn ? 0 : TITLE_Y, np_turn ? HDR_H : 20);
	if (!r->at)
		np_turn ^= 1;
}

/* The highlighted text scrolls when it does not fit. */
static void scroll_tick(void)
{
	static int last;
	if (np_open) {
		np_step();
		return;
	}
	memset(np_run, 0, sizeof(np_run));
	ui_scroll++;
	if (ui_scroll > UI_REST && covers_wait && cover_top() >= 0 && clock_ms() - wake_t < 4000)
		ui_scroll = UI_REST; /* the pictures come first: they are made where names are drawn */
	int moved = ui_scroll > UI_REST || last > UI_REST;
	last = ui_scroll;
	char khz[16];
	if (screen == S_HOME && sounding() && (ui_scroll & 1))
		draw_box(tiles[H_NOW].at.x + 6, tiles[H_NOW].at.y + 3, 18, 22);
	if (!moved)
		return;
	if (screen == S_HOME) {
		if (sel == H_NOW && g_width(&f_body, now_title(khz)) > BAR_W)
			draw_box(NOW_X, now_y() - 1, BAR_W, 17);
		else if (sel == H_BT && g_width(&f_body, bt_word()) > NAME_W)
			draw_box(LCD_W - NAME_W - 1, NAME_Y - 1, NAME_W, 17);
	} else if (grid_on()) {
		struct box b = entry(sel);
		int one = alone();
		if (ui_runs)
			draw_box(one ? 3 : b.x + (b.w > 60) * BESIDE, ui_runs - 1, one ? 122 : 62, 18);
	} else if (screen == S_APP) {
		if (ui_runs)
			draw_box(8, ui_runs, 113, 21);
	} else if (screen == S_ASK || screen == S_OUT) {
		if (title_runs)
			draw_box(0, (screen == S_ASK ? quest_y : OUT_Y) - 2, LCD_W, 20);
	} else if (screen == S_SONG) {
		if (title_runs)
			draw_box(SONG_X, 18, SONG_W, 31);
	} else if (!menu_on() && sel < list_count()) {
		char buf[NAME];
		struct item it;
		list_item(sel, &it, buf);
		if (g_width(&f_body, it.label) > label_w(&it))
			draw_box(8, ROW_Y0 + (sel - top) * ROW_H, 113, 21);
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

/* An empty battery cuts the power without notice. So a playing song's place is saved every five minutes, and a battery that reads low for
 * ten seconds on end is announced, and once more when it is nearly empty. */
static void battery_tick(uint32_t now)
{
	static uint32_t t;
	static int low;
	if (battery_look())
		draw_status();
	if (now - t < 1000)
		return;
	t = now;
	if (player_bell && !playing) { /* in a song it rings by itself */
		player_bell = 0;
		if (!on_air && chime_n < 0 && !(app && app->alone))
			chime_start(SND_GOAL);
	}
	if (now - save_t > 300000 || steps_late()) { /* only what has changed is written */
		save_t = now;
		settings_save();
	}
	if (battery_now > 3 || (battery_now & 1)) {
		low = 0;
	} else if (low < 10 || (low > 10 && low <= 20 && battery_now < 2)) {
		if (++low == 10 || low > 20) {
			light_up();
			show_toast(low == 10 ? "Battery low" : "Charge it now");
		}
	} else if (low == 10 && !app_busy) { /* as in save_later() */
		low++;
		settings_last((int)REC->how);
	}
}

/* Counts the sleep timer down; the last 20 seconds fade the sound out. The player goes off only when nothing has to ring
 * any more, and no card is half formatted. */
static void sleep_tick(void)
{
	uint32_t left = sleep_left(), mins = (left + 59999) / 60000;
	static uint32_t shown;
	int f = left >= 20000 || ringing ? 20 : (int)(left / 1000);
	if (!sleep_i)
		mins = 0;
	else if (!left && !ringing && app_busy != 2 && !(ticking.state & TIMER_RUNS)) {
		sleep_i = 0;
		settings_save();
		power_sleep(dark);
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
			show_toast("Any button: stay on");
		fade = f;
		apply_volume();
	}
}

/* Left alone, the player switches itself off before the battery is empty. On USB power it need not. */
static void idle_tick(uint32_t now)
{
	int32_t limit = idle_mins[set.idle_off] * 60000;
	if (!limit || sounding() || WALKING || (screen == S_REC && recapp_busy()) || busy_bt() || (battery_now & 1) || soak
	 || (ticking.state & (TIMER_RUNS | WATCH_RUNS))) {
		used_t = now;
	} else if ((int32_t)(now - used_t) > limit) {
		settings_save();
		power_sleep(dark);
	}
}

/* The built-in storage is put in order while nobody looks or listens: up to ten seconds each time, or until a button is pressed (nand.c). Then what has
 * waited for that is saved. If it had to close, a new start opens it again: when the battery is good enough, and when nothing is to be heard, unless
 * some of it cannot even be read. After four such starts, one soon after the other, it stays as it is. */
#define SOON 600000u
static SELDOM void store_tick(uint32_t now)
{
	static uint32_t t;
	static int more = 1, again = -1;
	int closed = nand_closed(), to_read = !dark && (tape_news[0] || toast[0]); /* why a recording has ended, for example */
	if (closed && again < 0)
		again = LAST->how == REPAIRED && now < SOON ? (int)LAST->fault[1] + 1 : 0;
	if (closed && again < NAND_STARTS && !recording() && !tape_on && !app_busy && !to_read && !(ticking.state & NOT_SEEN) && !battery_weak() && (closed > 1 || !sounding()))
		power_repair((uint32_t)again);
	/* where the light never goes out nobody looks once a minute has gone by without a button; then only what has to be done */
	int seen = !dark && ((int32_t)(now - wake_t) < 60000 || !nand_due() || (ticking.state & (TIMER_RUNS | WATCH_RUNS)));
	if (seen || sounding() || screen == S_REC || app_busy > 1 || busy_bt() || battery_now <= 3 || now - t < (more ? 3000u : 600000u))
		return;
	more = nand_tidy(0);
	if (!more)
		settings_save();
	t = clock_ms();
}

/* So does the light, much earlier. 1 = it is out, or on its way. */
static int light_tick(uint32_t now)
{
	static uint32_t t;
	if (dark)
		return 1;
	if (dim_to < 0) {
		if (!off_secs[set.screen_off] || now - wake_t <= off_secs[set.screen_off] * 1000u)
			return 0;
		dim_to = set.backlight;
	}
	if (dim_to == 1 && (ticking.state & BEDSIDE) && usb_powered())
		return 0;
	if (now - t >= 40) {
		t = now;
		backlight_on((uint8_t)(dim_to = dim_to > 0 ? dim_to - 1 : 0));
		if (!dim_to) {
			dim_to = -1;
			dark = 1;
			lcd_sleep(1);
		}
	}
	return 1;
}

#ifdef SIM
static void sim_check(void)
{
	int n = list_count();
	sim_must(sel >= 0 && (sel < n || !sel), "selection outside the list");
	sim_must(top >= 0 && top <= sel && sel < top + in_sight(), "selection out of sight");
	sim_must(!tiled() || !(top & 1), "tiles out of step");
	sim_must(playing || (!np_open && !opening && !live && !np_paused && screen != S_SONG && (screen != S_OUT || on_air || APP_ALONE)), "player screen without a song");
	sim_must(on_air ? !playing : !air_paused && screen != S_RADIO && radio_state == RADIO_OFF, "the radio, and where it stands");
	sim_must(screen != S_DEV || dev < bt_ndev, "device menu without a device");
	sim_must((screen != S_APP && screen != S_RADIO && screen != S_REC) || app || np_open, "a program that is not there");
	sim_must(!app_under || np_open || screen == S_SONG || screen == S_OUT || screen == S_ASK, "a program under nothing");
	sim_must(screen != S_ASK || ask != ASK_APP || (app && !np_open), "a question whose program is gone");
	sim_must(!np_open || (screen != S_SONG && screen != S_OUT && screen != S_ASK), "Now playing over its own menu, which leads back to it");
	sim_must(!app || app_shows() || screen == S_REC || screen == S_SONG || screen == S_OUT || screen == S_ASK, "a program without its screen");
	sim_must(!app || !app->alone || (!playing && !on_air), "a program that needs the sound for itself");
	sim_must(win_at >= 0 && win_at <= win_all, "place in the folder");
	sim_must(screen != S_SETTINGS || n <= in_sight(), "settings out of sight");
	for (int s = 0; s < NSETTINGS; s++)
		sim_must(group_of[s], "a setting without a tile");
}
#endif

static void card_tick(uint32_t now);
static void clock_tick(void);
static void taken_over(void);
static void cable_tick(void);
static void back(void);

/* sleep timer; messages; screen timeout; scrolling; pictures; Bluetooth. Draws what changed. */
static void ticks(void)
{
	static uint32_t step_t;
	if (lamp)
		light_up();
	tele_update();
	if (usb_wish >= USB_DRIVES)
		taken_over();
	clock_tick(); /* first: nothing else is about to begin */
	cable_tick();
	bt_tick();
	bt_list();
#ifdef SIM
	sim_check();
	sim_turn();
#endif
	uint32_t now = clock_ms(); /* not earlier: a message shown by bt_tick() would lie in the future */
	keys_seek = moving() || (screen == S_APP && app->seek); /* there, holding Next / Prev winds, or turns the dial */
	/* Play held leads to what sounds, or sounded last. Not from there, nor out of a question, or of work that is going on; and a film is
	 * what sounds itself. */
	keys_hold = (playing || on_air || (play_name[0] && HAS(store_of(play_dir)))) && !moving() && !ringing && screen != S_ASK && screen != S_OUT
		&& !(app && (app->alone || app_now > APP_RADIO));
	if (soak && !ringing)
		soak_tick(now);
	sleep_tick();
	idle_tick(now);
	battery_tick(now);
	store_tick(now);
	now = clock_ms();
	message_tick(now);
	if (jump_on && now - jump_t > 700) {
		jump_on = 0;
		title_line();
	}
	if (busy_bt())
		wake_t = now;
	in_place();
	if (app && (app_busy || app_now == APP_LIBRARY) && (dark || np_open)) /* the Library goes on reading, and writing down what is to be played */
		app->tick();
	now = clock_ms(); /* it may have lit the display */
	if (app_busy == APP_OVER)
		app_end(0);
	if (app_busy)
		used_t = now;
	if (dark)
		return;
	if (!app_busy) /* a program at work sees for itself whether the card is in; one that is being formatted cannot be read */
		card_tick(now);
	if (light_tick(now))
		return;
	tape_told();
	if (left && now - step_t >= 10) {
		step_t = now;
		slide_step();
	} else if (unsaved && !left) {
		unsaved = 0;
		settings_save();
	}
	if (now - scroll_t > scroll_ms) {
		scroll_t = clock_ms();
		scroll_tick();
		scroll_ms = clock_ms() - scroll_t;
		scroll_ms = scroll_ms < 20 ? 45 : 3 * scroll_ms; /* the covers begin anew after each drawing: slow ones leave them time to get on */
	}
	if (app_shows() && !np_open)
		app->tick();
#ifdef SIM
	int wall_was = have_wall;
	if (!left && !(screen == S_APP && app_full))
		sim_settled(draw_screen, moving() ? 1 : own_page() ? 2 : screen == S_HOME && sounding() ? 3 : 0);
	if (wall_was != have_wall) /* the check was the first to miss the card */
		draw_screen();
#endif
	if (!left && !app && screen == S_HOME)
		covers_ready();
	if (!left) {
		int i = cover_step(cover_top());
		if (i >= COVER_SONG || (i >= 0 && alone())) /* what is known of it, too, and the light around it */
			draw(0, LCD_H);
		else if (i >= 0)
			draw_lit(entry(i));
	}
}

/* A press while the buttons are locked, or the end of that. In a pocket this happens all the time: a dark screen is lit only as
 * long as it takes to read, and it does not count as use. */
static void locked(void)
{
	int was = dark;
	uint32_t off = off_secs[set.screen_off] * 1000u;
	light_up();
	if (was && keys_lock && off)
		wake_t -= off - 3000;
	show_toast(keys_lock ? "Hold \ue001 to unlock" : "Unlocked");
}

/* 1 = this press only woke the screen */
static int wake(int k)
{
	int cancel = 0;
	if (k == KEY_NONE)
		return 0;
	if (k == KEY_LOCKED) {
		locked();
		return 1;
	}
	hand_t = used_t = clock_ms();
	if ((uint8_t)*toast == 0xee) { /* the sign of a button, and what it does: no longer, once one is pressed */
		*toast = 0;
		title_line();
	}
	tele.last_key = (uint32_t)k;
	tele.keys++;
	tele.trail[tele.keys % 64][0] = (uint8_t)(np_open ? 100 : screen);
	tele.trail[tele.keys % 64][1] = (uint8_t)sel;
	if (fade < 20) { /* any key stops the sleep timer in its last seconds */
		sleep_i = 0;
		fade = 20;
		apply_volume();
		show_toast("Staying on");
		cancel = 1;
	}
	/* In the dark the volume and the power menu work as always, and the player's keys on its own screen. What they do to the sound comes first:
	 * whoever presses Play then wants silence now. Meanwhile the panel wakes up, and ticks() switches the light on. */
	int was = dark, heard = k == KEY_VOLUP || k == KEY_VOLDN || (moving() && (k == KEY_PLAY || k == KEY_NEXT || k == KEY_PREV || k == KEY_FWD || k == KEY_RWD));
	if (was && heard && !cancel && (playing || on_air)) {
		lcd_sleep(0);
		lamp = 1;
		return 0;
	}
	light_up();
	if (k == KEY_LONG) {
		if (!ringing) /* that was to stop the alarm: clockapp.c */
			show_toast("Hold \ue001 to switch off"); /* as Play does it with other players */
		return 1;
	}
	return cancel || (was && !heard && k != KEY_POWER);
}

static void recapp_background(void)
{
	tele_update();
	if (usb_wish >= USB_DRIVES)
		taken_over();
	bt_poll();
	if (battery_look())
		recapp_title();
	uint32_t now = clock_ms();
	message_tick(now);
	idle_tick(now);
	light_tick(now);
	clock_tick();
}

void recapp_light(void) { light_up(); }

/* ---------- playing ---------- */

/* Nothing waits for the headphones any more. If they are not looked for either, that is no news now; what sounds next will ask. */
static void forget_away(void)
{
	bt_resume = 0;
	if (bt_away && !bt_retry && bt_state != BT_CONNECTING && screen != S_BT)
		bt_away = BTA_LAST;
}

/* The sound has just stopped. If that is because headphones are away, it waits for them without a word right after they were lost; but
 * for those of the last time, or when they are not looked for any more, somebody has to say where it is to go. `here`: it is on show. */
static int ask_where(int here)
{
	if (!here || !bt_resume || !bt_away || (bt_away != BTA_LAST && (bt_retry || bt_state == BT_CONNECTING)))
		return 0;
	over_open(S_OUT);
	return 1;
}

static void air_close(void)
{
	if (!on_air)
		return;
	radio_stop();
	guard_off();
	on_air = air_paused = bt_resume = 0;
	settings_save();
	tape_told();
}

static void ask_now(int what, const struct quest *q);
int ask_tape(void)
{
	static const struct quest q = { &i_radio, "Recording", "\nIt ends, and is saved", "Keep recording", "Stop it" };
	if (tape_on)
		ask_now(ASK_TAPE, &q);
	return tape_on;
}

static char req_dir[256], req_name[256];
static uint32_t req_pos, req_secs;
EXTRA uint8_t play_one;

void play_request(const char *d, const char *name, uint32_t pos, uint32_t secs)
{
	if (!*name || ask_tape()) /* the last song, and there is none; or not yet */
		return;
	strcpy(req_dir, d); /* first: closing the radio may need the memory where these are */
	strcpy(req_name, name);
	air_close();
	cut_song = 0;
	if (d != play_dir && d != WORK->path) /* a song from elsewhere: no more of the playlist */
		*play_list = 0;
	if (d != play_dir) /* else the same one goes on */
		play_one = 0;
	req_pos = pos;
	req_secs = secs;
	req = 1;
	stop_req = playing;
	guard_play_since(hand_t); /* an explicit Play: may use the speaker when nothing is plugged in */
}

int play_from(const char *list, int n)
{
	if (ask_tape())
		return 1;
	if (!list_open(list) || !list_take(n))
		return 0;
	np_idx = n;
	strcpy(play_list, list);
	play_request(WORK->path, list_name(), 0, 0);
	return 1;
}

static void show_dir(int row);
static void ask_over(int yes);
/* The question whether to delete it was about the one before: a song; or a recording in the Recorder's list, and Next on the headphones has
 * chosen another one there. Now playing never opens over the question of a program: that would make room, and could not take the answer. */
static void ask_no_more(void)
{
	if (screen == S_ASK && (ask == ASK_SONG || opening))
		ask_over(0);
}

MORE void song_view(void)
{
	np_open = 1;
	draw_screen();
}

static MORE void np_show(void)
{
	np_open |= opening && screen != S_SONG; /* the menu of the one before stays, and is that of this one now */
	opening = 0;
	draw_screen();
}

static void np_start(uint32_t hz, uint32_t ch, uint32_t kbps)
{
	(void)hz;
	(void)ch;
	(void)kbps;
	np_paused = np_fill = 0;
	np_sec = -1; /* a long way to its sound is no part of the song */
	memset(np_bar, 0, sizeof(np_bar));
	memset(np_run, 0, sizeof(np_run));
	ui_scroll = 0;
	live = 1; /* first: Home shows it */
	if (screen == S_SONG)
		fav_look();
	np_show();
	if (!vol) /* the reason why nothing is heard */
		show_volume();
}

static void np_progress(uint32_t pos, uint32_t total)
{
	set.pos = player_pos;
	set.secs = player_secs;
	np_fill = player_total_secs ? (int)(player_secs * (LCD_W - 16) / player_total_secs) : total ? (int)((uint64_t)pos * (LCD_W - 16) / total) : 0;
	np_fill = np_fill > LCD_W - 16 ? LCD_W - 16 : np_fill;
	int sung = lyrics_tick(), y = 144, was = np_sec;
	if ((int)player_secs != np_sec || sung) {
		np_sec = (int)player_secs;
		if (sung) {
			ui_scroll = 0;
			y = TITLE_Y;
		}
		if (!live || np_paused) /* still looking for its sound: nothing of the song before is to stay; or wound: the arc has to follow */
			draw_screen();
		else if (!np_open)
			bar_step();
		else {
			draw(y, LCD_H - y);
			if ((was < NP_WHICH) != (np_sec < NP_WHICH))
				draw(0, HDR_H);
		}
	}
	ticks();
}

static void np_levels(const uint8_t *lv, int n)
{
	static int row = VIZ_END;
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
	if (!moving())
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
	np_show();
	bt_resume = paused && guard_lost();
	if (paused) {
		if (lamp) /* saving may take a while */
			light_up();
		settings_save();
		if (np_open && !have_vol()) /* what M does has changed */
			show_toast("\ue004 Menu");
	}
	ask_where(np_open);
}

/* This board has volume buttons (their pins rest high): M is free for the song's options. */
int have_vol(void) { return keys_have_vol || (GPIO_IN(PIN_VOLDN) >> (PIN_VOLDN & 31) & 3) == 3; }

static void np_key(int k) { volume_step(k == KEY_MENU || k == KEY_VOLUP ? 1 : -1); }

/* Every poll of the running player: its own screen lets the player have the keys, any other screen
 * is worked by the normal interface while the music goes on. */
static void land_song(void);
static int np_wake(int k)
{
	int from_headset = remote && k == remote;
	if (k != KEY_NONE)
		remote = 0;
	if (stop_req)
		return 2;
	if (k == KEY_NONE)
		return 0;
	if (!from_headset && wake(k))
		return 1;
	/* The Recorder has the marks of its recordings, and knows which one is next */
	if ((np_open || from_headset) && (k == KEY_NEXT || k == KEY_PREV) && (app || app_under) && app_now == APP_RECORDER && !doomed
	 && app_again(app_now, 0) && app->key(k == KEY_NEXT ? KEY_FWD : KEY_RWD))
		return stop_req ? 2 : 1;
	if (from_headset) /* straight to the player, and a dark screen stays dark */
		return 0;
	if (k == KEY_POWER) { /* the player opens the menu: save first, as it may switch off */
		settings_save();
		return 0;
	}
	if (np_open) {
		if (k == KEY_MENU && (have_vol() || np_paused)) { /* nobody needs it louder now */
			np_told = 1; /* the way there is known */
			over_open(S_SONG);
			fav_look();
			draw(SONG_Y + (SET_TONE + 1) * 22, 20); /* its row */
			return 1;
		}
		if (k != KEY_BACK)
			return k == KEY_PLAY && np_paused && bt_away && guard_jack() != JACK_PHONES ? over_open(S_OUT), 1 : 0;
		np_open = 0;
		ui_scroll = 0;
		if (screen == S_APP) /* "Next mark": in its list Next is for something else */
			ui_hush();
		if (screen == S_MUSIC && !browse) /* the books are where they were */
			land_song(); /* the player may have moved on since */
		draw_screen();
		return 1;
	}
	if (k != KEY_VOLUP && k != KEY_VOLDN) /* whoever has moved on is not called back */
		opening = 0;
	ui_key(k);
	return stop_req ? 2 : 1;
}

static void card_changed(const char *what);
static struct player_ui np_ui = { np_start, np_progress, np_pause, np_key, np_levels, ticks, np_wake };

static void run_player(void)
{
	static char path[520];
	int bad = 0, known = 0, gone = 0, heard = 0;
	playing = 1;
	for (;;) {
		if (req) {
			strcpy(play_dir, req_dir);
			strcpy(play_name, req_name);
			player_resume_pos = req_pos;
			player_resume_secs = req_secs;
			set.pos = req_pos;
			set.secs = req_secs;
			req = stop_req = tone_off = 0; /* a song that is asked for sounds as it should */
			pick_afresh();
			known = play_one; /* its number is that in the list of the Recorder */
			opening = !app || beside(); /* or it plays beside a program */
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
		np_sec = favourite = -1;
		ask_no_more();
		int what = screen == S_SONG ? setting(sel) : 0;
		lyrics_open(path);
		can_go = can_write(store_of(path));
		doomed = 0;
		if (what > SONG_FOLDER) { /* the same row, wherever it is now; or the one before it */
			int row = list_count() - 1;
			while (setting(row) > what)
				row--;
			show_dir(row);
		}
		uint32_t errors = sd_errors;
		int r = player_play(path, &np_ui);
		if (r == PLAYER_ERROR && !live && sd_errors != errors) /* the card failed before the song began */
			r = player_play(path, &np_ui);
		live = np_paused = 0;
		player_resume_pos = player_resume_secs = 0;
		fav_save();
		if (doomed) { /* now nobody reads it any more */
			doomed = f_unlink(path) == FR_OK;
			if (doomed && np_sign() != &i_music) { /* its marks */
				strcpy(strrchr(path, '.'), ".MRK");
				f_unlink(path);
			}
			store_rev++; /* the Library counts the songs of a folder.. */
			app_works |= 2; /* ..and looks again at once */
			if (doomed && screen == S_MUSIC)
				show_dir(folder_read());
			show_toast(doomed ? "Deleted" : "Can't delete it");
		}
		if (stop_req) {
			stop_req = 0;
			if (req)
				continue;
			break;
		}
		uint32_t pos = set.pos, secs = set.secs;
		set.pos = set.secs = 0;
		if (r == PLAYER_ERROR && store_of(play_dir) == CARD && !disk_card()) { /* go on from here when it is back */
			card_start();
			gone = 1;
		} else if (r >= PLAYER_ERROR) {
			show_toast(r == PLAYER_UNREAD ? "Can't open: try again" : "Can't play file");
		}
		if (gone || (r == PLAYER_UNREAD && !heard)) {
			set.pos = pos;
			set.secs = secs;
			break;
		}
		if (r >= PLAYER_ERROR) { /* unreadable: say so and move on, but never loop forever */
			if (!bad && !np_open)
				draw_screen(); /* the song before has no playing sign any more */
			ticks();
			int k = keys_poll(); /* any key ends a row of unreadable files */
			wake(k);
			if (++bad > np_total || (k != KEY_NONE && k != KEY_LOCKED))
				break;
		} else {
			bad = 0;
			heard = 1;
		}
		if (r == PLAYER_DONE && set.repeat == REPEAT_ONE)
			continue;
		if (r == PLAYER_PREV && player_secs > 3) /* first press restarts the song, second goes back */
			continue;
		int mixed = set.shuffle, key = r == PLAYER_NEXT || r == PLAYER_PREV, how = (r == PLAYER_PREV ? PICK_PREV : PICK_NEXT) + 2 * mixed;
		if ((play_one && (doomed || !key)) /* one that the Recorder has played: no other follows it */
			|| (!pick(how, set.repeat == REPEAT_ALL || soak || (key && (set.repeat || *play_list)))
			&& (set.repeat || !heard || !folder_on(how, path)) && !(key && pick(how, 1)))) { /* no other folder instead of one that cannot be played */
			if (doomed) /* it was the only one */
				*play_name = 0;
			break;
		}
		known = *play_list || !mixed; /* its number: without reading the folder again */
	}
	if (screen == S_OUT)
		over_close();
	playing = np_open = opening = live = np_paused = 0;
	forget_away();
	guard_off();
	settings_save();
	ask_no_more();
	if (screen == S_SONG)
		over_close();
	else
		draw_screen();
	if (gone)
		card_changed("Card removed");
}

/* ---------- the radio ---------- */

static void go(int s, int row);

static void air_pause(int paused)
{
	if (paused) {
		radio_stop();
		guard_quiet();
	} else {
		if (bt_away && guard_jack() != JACK_PHONES) {
			over_open(S_OUT);
			return;
		}
		guard_user_play();
		radio_start();
	}
	air_paused = paused;
	bt_resume = paused && guard_lost();
	if (!ask_where(screen == S_RADIO))
		draw_screen();
}

static void app_begin(int which);

/* its screen; and the radio, if it is off */
static void air_open(void)
{
	if (!on_air) {
		radio_khz = set.radio ? (regions[set.region].low + set.radio - 1u) * FM_STEP : 0;
		memset(np_bar, 0, sizeof(np_bar));
	}
	app_begin(APP_RADIO);
	if (on_air || !app)
		return;
	on_air = 1;
	guard_user_play();
	radio_start();
	if (!vol)
		show_volume();
}

void air_view(int own)
{
	screen = own ? S_RADIO : S_APP;
	ui_scroll = 0;
	draw_screen();
}

int air_key(int k)
{
	if (k != KEY_PLAY && k != KEY_NEXT && k != KEY_PREV)
		return 0;
	if (k == KEY_PLAY || air_paused)
		air_pause(!air_paused);
	if (k != KEY_PLAY && !air_paused) /* now it is known where the sound is to go */
		radio_search(k == KEY_NEXT ? 1 : -1);
	return 1;
}

/* Every millisecond or so while it is in use. */
static void air_tick(void)
{
	static uint32_t seen, khz, since, piece_t;
	static int jack;
	uint8_t lv[NBANDS];
	int n = 0;
	uint32_t now = clock_ms();
	if (!on_air)
		return;
	player_fill(); /* a recording waits for that */
	guard_poll();
	guard_take_event(); /* put in: it goes on in them */
	if (jack != guard_jack()) {
		jack = guard_jack();
		seen--;
		if (jack == JACK_PHONES && radio_nothing) /* now there may be something */
			radio_search(1);
	}
	if (!air_paused) {
		if (guard_must_pause()) {
			air_pause(1);
			return;
		}
		radio_poll();
		if (khz != radio_khz) {
			khz = radio_khz;
			since = now;
		} else if (radio_state == RADIO_ON && now - since > 3000 && radio_keep()) {
			settings_save();
		}
	}
	if (dark)
		return;
	if (!air_paused) {
		const int16_t *s = radio_piece(&n);
		if ((s || now - piece_t > 40) && player_levels(lv, s, n)) { /* the picture goes on in silence */
			piece_t = now;
			audio_idle = 10 * CYCLES_PER_MS;
			np_levels(lv, NBANDS);
		}
	}
	if (seen != radio_rev) {
		seen = radio_rev;
		now_bar = -2; /* all of the tile */
	}
	bar_step();
}

/* ---------- navigation ---------- */

/* scrolls just far enough to have the selected entry in sight */
static void follow(void)
{
	int step = 1 + tiled(), row = sel / step * step;
	if (sel < top)
		top = row;
	else if (sel >= top + in_sight())
		top = row + step - in_sight();
}

static void go(int s, int row)
{
	screen = s;
	sel = row;
	top = ui_scroll = 0;
	if (s != S_HOME)
		follow();
	slide(0);
	draw_screen();
}

/* A song that had to end for a program is there to go on with, or the radio. That is asked here, where Play is the answer. */
static void go_home(void)
{
	int again = playing || on_air ? 0 : cut_song;
	if (again)
		home_sel = again > 1 ? H_RADIO : H_NOW;
	go(S_HOME, home_sel);
	if (again) {
		cut_song = 0;
		show_toast(again > 1 ? "Continue the radio?" : "Continue your song?");
	}
}

/* the list that has this setting, highlighted there */
static MORE void go_setting(int what)
{
	int row = 0;
	screen = S_SETTINGS;
	group = group_of[what];
	while (setting(row) != what)
		row++;
	go(S_SETTINGS, row);
}

/* a folder has just been read: shows it, this row highlighted */
static void show_dir(int row)
{
	sel = row;
	top = 0;
	follow();
	slide(0);
	draw_screen();
}

/* highlights the song that plays if it is in the folder on show */
static void land_song(void)
{
	int i = 0;
	while (i < nent && !is_playing(i))
		i++;
	sel = i < nent ? i : *play_list ? folder_read() : folder_of_song();
	follow();
}

/* What entry i stands for. A folder of photos with only one thing in it leads on to that. */
static void enter(int i)
{
	int row;
	while ((row = folder_enter(i)) >= 0 && browse == PHOTOS && nent == 1)
		i = 0;
	if (row < -1) {
		app_begin(APP_PHOTOS);
		return;
	}
	show_dir(row < 0 ? i : row);
	if (row < 0)
		show_toast("Name too long");
}

static void open_files(int kind)
{
	screen = S_MUSIC;
	ui_scroll = 0;
	browse = kind;
	int row = folder_top();
	if (!nent && !playing && !tape_on) { /* another look, for what has changed since the last; not under an open file */
		store_mount(OWN);
		card_start();
		row = folder_top();
	}
	if (kind && nent == 1) /* nothing to choose from */
		enter(0);
	else
		show_dir(row);
}

/* ---------- programs of their own (app.h) ---------- */

static int more_sel; /* the tile in More: the number of the program, but behind the first one is a gap */
struct app_row app_row;
#define OF_FILES(which) ((uint32_t)(which) - PHOTOS < KINDS - PHOTOS) /* programs that show files of the kind with the same number */
_Static_assert((int)APP_PHOTOS == PHOTOS && (int)APP_BOOKS == BOOKS, "programs out of step with the kinds of files");
uint16_t app_next;
uint8_t app_page;

/* returns the screen with the row that opened it, if there was one */
int app_quit(void)
{
	int to = app_row.back, open = app || app_under;
	app_row.back = 0;
	jump_on = 0; /* its text is the program's */
	if (app_under) /* it may have something to put in order */
		app_again(app_now, 1);
	if (app && app->close)
		app->close();
	if (open) {
		app_unload();
		app_full = 0;
		from_screen = S_MORE; /* over a song that was chosen in it something may still be open: that has the tiles below it now */
		from_sel = more_sel;
	}
	return to;
}

/* A program goes back to its row on screen `to`, or, if that is of a song which is over by now, to what lay below. */
static MORE void row_end(int to)
{
	if (to == S_MUSIC) {
		if (app_row.row) { /* the bar below its folders */
			screen = to;
			show_dir(folder_find());
		} else { /* there was nothing in it */
			open_files(browse);
		}
		return;
	}
	from_screen = app_row.screen;
	from_sel = app_row.sel;
	from_top = app_row.top;
	if (to == S_SONG && from_screen == S_MUSIC)
		from_sel = folder_again();
	if (to == S_SONG && !playing) {
		screen = to;
		over_close();
	} else if (to == S_SONG) {
		go(to, app_row.row);
	} else {
		go_setting(app_row.row);
	}
}

/* on to the next, or back to where it was opened, or to what an alarm has interrupted */
static void app_end(const char *why)
{
	int next = app_next;
	int then = ringing, air = app_now == APP_RADIO, on = air && sounding() && radio_state != RADIO_FAILED; /* the radio plays on without it */
	if (APP_ALONE)
		forget_away();
	int to = app_quit(), served = app_now == APP_USB && USB_SERVED;
	if (served)
		usb_wish = USB_CONTENT;
	if (then && !open_app) {
		ringing = 0;
		apply_volume();
		open_app = then & THEN_APP;
		hand_t -= 3000; /* it was the Clock that has pressed Back */
	}
	if (open_app) {
		screen = S_HOME; /* not to be seen */
		return;
	}
	if (next) {
		app_next = (uint16_t)(next >> 8);
		if (next == NEXT_MUSIC) {
			open_files(MUSIC);
		} else {
			app_row.back = to;
			app_begin((next & 0xff) - 1);
		}
	} else if (then || served) {
		go_home();
	} else if (air) {
		home_sel = on ? H_NOW : H_RADIO;
		if (!on) {
			air_close();
			forget_away();
		}
		go_home();
	} else if (to) {
		row_end(to);
	} else if (OF_FILES(app_now)) {
		screen = S_MUSIC;
		int row = folder_again();
		if (browse == PHOTOS && nent == 1) /* it was entered without being chosen */
			back();
		else
			show_dir(row);
	} else if (app_now == APP_USB) {
		open_files(browse);
	} else {
		go(S_MORE, more_sel);
	}
	if (why)
		show_toast(why);
}

static void app_begin(int which)
{
	app_now = which;
	if (which < APPS)
		more_sel = which + (which > 0); /* also after an alarm: its settings are there */
	screen = which == APP_RADIO ? S_RADIO : S_APP;
	ui_show(theme_idx);
	sel = top = ui_scroll = 0;
	if (!app_load(which)) {
		if (which == APP_CLOCK) { /* or it would be tried for ever */
			alarm_arm();
			ticking.state = 0;
		}
		app_end("Can't open: try again");
	} else if (!app->open())
		app_end("Can't show this file");
	else
		draw_screen();
}

/* From a row in Settings, the equalizer also in the options of the song. */
static MORE void row_from(int row)
{
	app_quit(); /* the Library or Files may be there, and only one has room */
	app_next = 0;
	app_row.back = screen;
	app_row.row = row;
	app_row.screen = from_screen;
	app_row.sel = from_sel;
	app_row.top = from_top;
}

static void row_open(int row, int which)
{
	row_from(row);
	app_begin(which);
}

/* Something else needs the sound: it starts once the player has returned. */
static void end_song(void)
{
	req = 0; /* a press on the headphones may have come at the same moment */
	cut_song = playing;
	stop_req = playing;
}

int app_alone(int which)
{
	if (ask_tape())
		return 0;
	int air = on_air && !air_paused;
	air_close();
	end_song();
	if (air)
		cut_song = 2;
	open_app = which + 1;
	return 1;
}

/* the last one, where it stopped; or the radio, if an alarm has interrupted that */
MORE void app_song(int on)
{
	if (on_air && (ringing & THEN_SOUND))
		air_pause(!on);
	else if (on)
		play_request(play_dir, play_name, set.pos, set.secs);
	else
		stop_req = playing;
}

/* A new minute in the title, and what is to ring: the Clock opens (clockapp.c), once everything else is closed. */
uint8_t ringing;
_Static_assert((int)PROGRAMS <= THEN_APP, "no room for the number of a program");
static MORE void clock_tick(void)
{
	int r = alarm_look();
	if ((r & NEW_MINUTE) && screen == S_HOME)
		draw(0, HDR_H);
	if (!(r & RINGS) || ringing || open_app || open_air || app_busy > 1) /* what is about to begin comes first, or it would get in between */
		return;
	ringing = (uint8_t)(RINGING | (app || app_under ? app_now + 1 : 0) | sounding() * THEN_SOUND);
	end_song();
	app_song(0);
	open_app = APP_CLOCK + 1;
}

void app_draw(int y, int h)
{
	if (!np_open || h == HDR_H) /* the song's screen lies over it; only the title line has a number of the Library's */
		draw(y, h);
}
void app_say(const char *text)
{
	show_toast(text);
	if (screen == S_SONG) /* a favorite could not be saved, perhaps long after its Yes */
		draw(SONG_Y, LCD_H - SONG_Y);
}
int app_volume(void) { return vol_on ? vol : -1; }
void app_awake(void)
{
	used_t = clock_ms();
	light_up(); /* a key of the headphones may have come while it was dark */
}

MORE int app_play(int on)
{
	if (on && bt_away && guard_jack() != JACK_PHONES) {
		over_open(S_OUT);
		return 0;
	}
	if (on)
		guard_user_play();
	else
		guard_quiet();
	bt_resume = !on && guard_lost();
	ask_where(screen == S_APP);
	return on;
}

void app_jump(const char *text)
{
	jump_text = text;
	jump_on = 1;
	jump_t = clock_ms();
	title_line();
}
const int *app_sound(uint32_t *ms)
{
	*ms = live && !np_paused ? budget : 16;
	return sounding() ? np_bar : 0;
}
int recording(void) { return app && app_now == APP_MIC && rec_active(); }

static int shows_card(void) { return app && OF_FILES(app_now) && store_of(file_dir) == CARD; } /* a program has one of its files open */

/* The folder on show may no longer be there, or there are more now. */
static void card_changed(const char *what)
{
	if (shows_card()) { /* under the choice where to play, too */
		app_end(what);
		return;
	}
	if (screen == S_ASK) /* it may be about that card */
		ask_over(0);
	if (screen == S_MUSIC) /* card_start() had a program in memory instead of the list, which may not be readable any more */
		show_dir(outdated() ? folder_top() : (folder_read(), sel < nent ? sel : 0));
	else
		draw_screen();
	show_toast(what);
}

/* A card went in or out: noticed without being asked. */
static HICODE void card_tick(uint32_t now)
{
	static uint32_t t, rest;
	int uses = playing && store_of(play_dir) == CARD;
	if (now - t < 1500 + rest || req || screen == S_REC || (playing && (np_open || uses) && !np_paused))
		return;
	t = now;
	int in = disk_card(), had = HAS(CARD), waits = store_state[CARD] == CUT_SHORT && room_for_one(); /* a program was in the way */
	rest = (clock_ms() - now) * 8; /* a worn one may take over a second each time and never get ready: no button is seen meanwhile */
	if (in ? in == 1 && sd_id == card_id && (had || card_bad) && !waits : !had && !shows_card()) { /* else a program has noticed it first */
		card_bad &= in;
		if (screen == S_MUSIC && outdated())
			show_dir(folder_top());
		return;
	}
	if (uses) { /* its song stops first */
		stop_req = 1;
		return;
	}
	card_bad = !card_start() && in;
	card_changed(!in ? "Card removed" : card_bad ? "Can't read card" : "Card ready");
}

static void open_bt(void)
{
	bt_auto_scan = bt_state != BT_CONNECTED;
	if (bt_state == BT_OFF || bt_state == BT_ERROR)
		bt_power(1);
	go(S_BT, bt_cur >= 0 ? 1 + bt_cur : known_row());
	bt_auto_sel = !sel;
}

static void bt_try(int i)
{
	bt_failed = -1 - i;
	bt_connect(i);
}

/* Everything as on a new player, at once. Only the song and its place stay. */
static MORE void start_afresh(void)
{
	settings_reset();
	sleep_i = 0;
	pick_afresh();
	backlight_on(set.backlight);
	volume_as_set();
	unsaved = 1;
}

static void ask_now(int what, const struct quest *q)
{
	quest = q;
	ask = what;
	asked_on = screen;
	asked_sel = sel;
	screen = S_ASK;
	sel = top = ui_scroll = 0;
	ui_hush(); /* "Deleted" a moment ago is not said of this one */
	draw_screen();
}

void app_ask(const struct icon *sign, const char *name, const char *line, const char *deed)
{
	static struct quest q;
	q.sign = sign;
	q.name = name;
	q.line = line ? line : "";
	q.keep = "Keep it";
	q.deed = deed ? deed : "Delete it";
	app_busy = 0;
	ask_now(ASK_APP, &q);
}

/* This system's own */
static void ask_first(int what)
{
	static const struct quest own[] = {
		[ASK_ORIGINAL] = { &i_gear, "Original system", "", "Stay here", "Go there" },
		[ASK_USB] = { &i_usb, "USB recovery", "", "Stay here", "Go there" },
		[ASK_RESET] = { &i_gear, "All settings", "", "Keep them", "Reset them" },
		[ASK_FORGET] = { &i_phones, 0, "", "Keep it", "Remove it" } };
	ask_now(what, &own[what]);
}

/* Back to where it was asked, and the deed if that was the answer */
static void ask_over(int yes)
{
	int stays = 1;
	screen = asked_on;
	sel = asked_sel;
	if (!yes) {
		if (app_shows())
			app->tick(); /* one that was only there to ask ends now: it is not to be seen again */
	} else if (ask == ASK_TAPE) {
		if (tape_on) /* else it has ended by itself, and the radio's code may be gone */
			tape_end();
		key_inject = KEY_PLAY;
	} else if (ask == ASK_APP) {
		stays = app->key(KEY_YES);
	} else if (ask == ASK_RESET) {
		start_afresh();
		show_toast("Settings are reset");
	} else if (ask == ASK_FORGET) {
		forgot = dev == bt_cur && bt_state == BT_CONNECTED;
		bt_auto_scan = 2;
		bt_forget(dev);
		screen = S_BT;
		sel = dev + 1;
		show_toast("Removed");
	} else if (ask == ASK_SONG) { /* run_player() does it, before the next song */
		doomed = 1;
		remote_next = KEY_NEXT;
		over_close();
		return;
	} else {
		settings_save();
		power_leave(ask == ASK_USB); /* and if it was called off, it is as if nothing had been */
	}
	if (!stays)
		app_end(0);
	else if (app_busy != APP_OVER)
		go(screen, sel);
}

static void redraw(void)
{
	if (screen == S_REC)
		recapp_redraw();
	else
		draw_screen();
}

static void do_power(void)
{
	int plays = on_air && !air_paused && !tape_on; /* a recording goes on */
	settings_save();
	if (APP_ALONE)
		app->key(KEY_POWER);
	if (plays) {
		radio_stop();
		guard_quiet();
	}
	powermenu();
	if (plays) {
		guard_settle();
		radio_start();
	}
	redraw();
}

/* A computer at the cable wants the player in USB recovery: that is asked where the power menu is, for the same things have to be
 * silent meanwhile. It is the first that a dark screen shows. For its drives nobody is asked: they come unless something goes on that an
 * alarm would wait for, too. */
static SELDOM void taken_over(void)
{
	if (usb_wish == USB_DRIVES) {
		int there = app && app_now == APP_USB; /* somebody has opened it already */
		usb_wish = there ? USB_SERVES : ringing ? USB_RINGS : recording() || tape_on ? USB_RECORDS : app_busy > 1 ? USB_WORKS : USB_SERVES;
		if (!there && usb_wish == USB_SERVES) {
			app_alone(APP_USB);
			if (screen == S_RADIO) { /* that is off now */
				app_quit();
				screen = S_HOME;
			}
		}
		return;
	}
	dark = dim_to = 0;
	do_power();
}

/* A cable has gone in, and there is a computer at its other end: is something to be copied? That is asked once, and only where it does not
 * get in the way of anything. */
static uint8_t offered = 1;
static SELDOM void cable_tick(void)
{
	if (!usb_powered() && !USB_IS_ON)
		offered = 0;
	if (offered || ringing || open_app || !usb_host())
		return;
	offered = 1;
	if (APP_ALONE || app_busy || on_air || trial_on)
		return;
	int locked = keys_lock;
	dark = dim_to = 0; /* what it had on show does not come up first */
	light_up();
	keys_lock = 0;
	battery_look(); /* it charges */
	if (!power_choose(P_COPY)) {
		browse = MUSIC;
		app_alone(APP_USB);
		return;
	}
	keys_lock = locked;
	redraw();
}

static int turn; /* the button of now: 1 = Next, -1 = Prev */
__attribute__((noinline)) uint8_t next_value(int v, int n) { return (uint8_t)((v + (turn < 0 ? n - 1 : 1)) % n); }

void light_step(void)
{
	if (!turn || set.backlight != (turn < 0 ? 2 : 10)) /* only Play goes round: nobody wants it dark all at once */
		set.backlight = (uint8_t)(2 + next_value(set.backlight - 2, 9));
	backlight_on(set.backlight);
}

void sleep_step(void)
{
	sleep_i = next_value(sleep_i, 4);
	sleep_t = clock_ms();
	strcpy(scratch, "Off in ");
	sleep_word(scratch + 7);
	draw_screen();
	show_toast(sleep_i ? scratch : "Sleep timer off");
}

/* to the screen of what sounds; 0 = nothing does */
static int show_now(void)
{
	if (playing)
		song_view();
	else if (on_air)
		air_open();
	return playing || on_air;
}

/* The last song, from Home. A recording has its list below it, as before the player was off: that has its marks, and knows which one is next. */
static void song_again(void)
{
	if (np_sign() != &i_music) {
		play_one = 1;
		app_begin(APP_RECORDER);
		play_one = app != 0; /* or it could not be read */
	}
	app_song(1);
}

static void activate(void)
{
	ui_scroll = jump_on = 0;
	slide(4); /* seen at once, however long the rest takes */
	slide_step();
	switch (screen) {
	case S_HOME:
		home_sel = sel;
		if (strchr(toast, '?')) /* go_home() has asked: this is the answer */
			ui_hush();
		switch (sel) {
		case H_MUSIC: open_files(MUSIC); break;
		case H_BT: open_bt(); break;
		case H_NOW:
			if (show_now())
				break;
			if (play_name[0] && there(store_of(play_dir))) {
				song_again();
				break;
			}
			open_files(MUSIC);
			if (play_name[0])
				show_toast("Put the card back in");
			break;
		case H_MORE: go(S_MORE, more_sel); break;
		case H_RADIO:
			if (on_air) {
				air_open();
				break;
			}
			end_song();
			open_air = 1;
			break;
		case H_SETTINGS:
			group = 0;
			go(S_SETTINGS, 0);
			break;
		default: key_inject = KEY_POWER;
		}
		break;
	case S_MORE:
		more_sel = sel;
		sel -= sel > 0;
		if (OF_FILES(sel))
			open_files(sel);
		else
			app_begin(sel);
		break;
	case S_MUSIC:
		if (!nent && at_top() && card_bad) {
			app_page = PAGE_CARD;
			row_open(0, APP_FILES);
		} else if (!nent) {
			if (at_top())
				app_alone(APP_USB);
		} else if (is_playing(sel)) {
			song_view();
		} else if (ent_kind(sel) == K_SONG && browse) {
			strcpy(file_dir, ent_dir(sel));
			strcpy(file_name, ent_name(sel));
			if (browse == VIDEOS)
				app_alone(APP_VIDEOS);
			else
				app_begin(browse);
		} else if (ent_kind(sel) == K_SONG && loose == LISTED) {
			if (!play_from(cwd, ent_number(sel)))
				show_toast("Can't play file");
		} else if (ent_kind(sel) == K_SONG) {
			play_request(ent_dir(sel), ent_name(sel), 0, 0);
		} else if (ent_kind(sel) == K_FIND) {
			row_open(1, APP_LIBRARY);
		} else {
			enter(sel);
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
		} else if (sel - 1 != bt_cur || bt_state != BT_CONNECTED) {
			bt_try(sel - 1);
		} else if (!show_now()) { /* on to what is to be heard there */
			home_sel = H_MUSIC;
			open_files(MUSIC);
		}
		break;
	case S_OUT:
		if (sel) {
			bt_stop();
			remote_next = KEY_PLAY;
		} else {
			if (!bt_retry)
				bt_reconnect();
			bt_away = BTA_LOST;
			bt_resume = 1;
		}
		over_close();
		break;
	case S_DEV:
		if (sel) {
			ask_first(ASK_FORGET);
			break;
		}
		if (dev == bt_cur && bt_state == BT_CONNECTED)
			bt_disconnect();
		else
			bt_try(dev);
		go(S_BT, dev + 1 < list_count() ? dev + 1 : 0);
		break;
	case S_STYLE:
		ui_set_theme(sel);
		draw_screen();
		break;
	case S_ASK: ask_over(sel); break;
	case S_SONG:
	case S_SETTINGS:
		if (menu_on()) {
			group = sel + 1;
			go(S_SETTINGS, 0);
			break;
		}
		int what = setting(sel);
		switch (what) {
		case SONG_FOLDER: /* highlighted there */
			app_quit();
			app_next = 0;
			screen = S_MUSIC;
			show_dir(folder_of_song());
			return;
		case SONG_LYRICS: lyrics_off = !lyrics_off; break;
		case SONG_FAVOURITE:
			fav_due = !fav_due;
			favourite = !favourite;
			settings_save();
			break;
		case SET_SHUFFLE:
			set.shuffle = !set.shuffle;
			pick_afresh();
			show_toast(set.shuffle ? "Shuffle on" : "Shuffle off");
			break;
		case SET_REPEAT:
			set.repeat = next_value(set.repeat, NREPEAT);
			show_toast(set.repeat == REPEAT_ALL ? "Repeat all" : set.repeat ? "Repeat one" : "Repeat off");
			break;
		case SET_SLEEP: sleep_step(); return;
		case SET_LIGHT: light_step(); break;
		case SET_TONE:
			set.tone = (uint8_t)tone_next(set.tone, 1);
			show_toast("\ue003 Edit");
			break;
		case SET_LIMIT:
			turn = -turn; /* the first one is the loudest */
			set.limit = next_value(set.limit, NLIMITS);
			apply_volume();
			strcpy(scratch, "Not louder than ");
			num_str(scratch + 16, limits[set.limit]);
			show_toast(set.limit ? scratch : "No limit");
			break;
		case SET_OFF: set.screen_off = next_value(set.screen_off, NSCROFF); break;
		case SET_IDLE:
			set.idle_off = next_value(set.idle_off, NIDLE);
			strcpy(scratch, "Off after 00 min");
			scratch[10] = (char)('0' + idle_mins[set.idle_off] / 10);
			show_toast(idle_mins[set.idle_off] ? scratch : "Stays on");
			break;
		case SET_STYLE: go(S_STYLE, theme_idx); return;
		case SET_GUARD:
			jack_guard = !jack_guard;
			show_toast(jack_guard ? "Unplug: it pauses" : "Unplug: it plays on");
			break;
		case SET_SOUNDS: set.chime_off = !set.chime_off; break;
		case SET_OWN:
		case SET_CARD:
			app_page = what == SET_OWN ? PAGE_OWN : PAGE_CARD;
			row_open(what, APP_FILES);
			return;
		case SET_COPY:
			browse = MUSIC;
			if (app_alone(APP_USB))
				row_from(what);
			return;
		case SET_RESET: ask_first(ASK_RESET); return;
		case SET_ORIGINAL: ask_first(ASK_ORIGINAL); return;
		case SET_USB: ask_first(ASK_USB); return;
		case SONG_DELETE:
			app_ask(np_sign(), np_title(), 0, 0);
			ask = ASK_SONG;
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
		show_now();
	} else if (screen == S_STYLE) {
		unsaved = 1;
		go_setting(SET_STYLE);
	} else if (screen == S_SONG) {
		unsaved = 1;
		over_close();
	} else if (screen == S_ASK) {
		ask_over(0);
	} else if (screen == S_MUSIC && !at_top()) {
		if (browse != PHOTOS || nent > 1) { /* else it is only passed over, and not on show */
			slide(4); /* reading a big folder takes a moment */
			slide_step();
		}
		int row = folder_up();
		if (browse && nent <= 1 && (browse == PHOTOS || at_top())) /* it was entered without being chosen */
			back();
		else
			show_dir(row);
	} else if (screen == S_MUSIC && browse) {
		go(S_MORE, more_sel);
	} else if (screen == S_DEV) {
		go(S_BT, dev + 1);
	} else if (screen == S_OUT) {
		over_close();
	} else {
		if (screen == S_BT && bt_away >= BTA_MOVED && !bt_retry && bt_state != BT_CONNECTING)
			bt_reconnect(); /* searched and chose nothing: back to the ones from before */
		unsaved = 1;
		if (screen == S_SETTINGS && group) {
			int tile = group - 1;
			group = 0;
			go(S_SETTINGS, tile);
		} else {
			go_home();
		}
	}
}

/* Play held: as through Home's wide tile, but Back leads from there to where it was held. A program is closed for it, except for those that
 * may lie under Now playing. */
static void go_now(void)
{
	app_next = 0;
	np_open = playing; /* nothing else is to be seen on the way */
	if (on_air)
		app_quit(); /* also the radio's lists: it opens again */
	else if (app && !beside())
		app_end(0);
	if (screen == S_SONG)
		back();
	else if (!show_now())
		app_song(1);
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

/* the rows with a value; but the tone has a screen of its own */
#define VALUED (1u << SET_SHUFFLE | 1u << SET_REPEAT | 1u << SET_SLEEP | 1u << SET_LIMIT | 1u << SET_LIGHT | 1u << SET_OFF | 1u << SET_IDLE \
	| 1u << SET_GUARD | 1u << SET_SOUNDS | 1u << SONG_LYRICS | 1u << SONG_FAVOURITE)
_Static_assert(NROWS < 32, "too many rows");

/* the first of a name, without its accent */
static uint32_t letter(int i)
{
	const char *s = ent_name(i);
	return g_plain(g_next(&s));
}

/* one key press on any screen except the player's own and the recorder */
static void ui_key(int k)
{
	turn = k == KEY_NEXT ? 1 : k == KEY_PREV ? -1 : 0;
	bt_list();
	if (k == KEY_NOW) {
		if (keys_hold)
			go_now();
		return;
	}
	if (app_shows() && (ringing || (k != KEY_VOLUP && k != KEY_VOLDN && k != KEY_POWER))) {
		if (!app->key(k))
			app_end(0);
		return;
	}
	int n, old = sel, top_was = top, quick = fast(k), across = k == KEY_NEXT || k == KEY_PREV, d = k == KEY_MENU || k == KEY_PREV ? -1 : 1;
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
	n = list_count();
	if (screen == S_HOME) {
		home_key(k);
	} else if (tiled()) {
		int two = 1 + in_twos(), rows = (n + two - 1) / two; /* beside each other */
		if (k == KEY_NEXT && alone()) {
			activate();
			return;
		}
		if (k == KEY_PREV && (!sel || alone()) && (menu_on() || !win_at)) {
			back();
			return;
		}
		sel += across ? d : two * d;
		if (k == KEY_DOWN && sel >= n && old / two < rows - 1)
			sel = n - 1; /* the last row is half full */
		if (sel < 0 || sel >= n) {
			int row = screen == S_MUSIC ? folder_step(d) : -1;
			if (row >= 0) {
				sel = row;
				top = 0;
				old = -1;
			}
			else if (k == KEY_NEXT)
				sel = 0;
			else
				sel = k == KEY_DOWN ? old % two && n > 1 : (rows - 1) * two + old % two < n ? (rows - 1) * two + old % two : n - 1;
		}
		if (gap(sel))
			sel += k == KEY_NEXT ? 1 : -1;
	} else {
		int letters = screen == S_MUSIC && grid; /* so long a list of folders that Next and Prev go to where another one begins */
		if (across && !letters) {
			int row = screen == S_SETTINGS || screen == S_SONG ? setting(sel) : NROWS;
			if (d < 0 && !(VALUED >> row & 1)) {
				back();
			} else if (bt_menu()) {
				dev = sel - 1;
				go(S_DEV, 0);
			} else if (row == SET_TONE) {
				row_open(SET_TONE, APP_TONE);
			} else if (screen != S_ASK && (screen != S_BT || sel)) { /* only Play means yes; and right on the switch would turn it off */
				activate();
			}
			return;
		}
		if (!n)
			return;
		do
			sel += d;
		while (across && sel > 0 && sel < n && letter(sel) == letter(sel - 1));
		if (quick && !across && n > 2 * ROWS) {
			sel += 5 * d;
			if (d < 0 ? sel < 0 && old : sel >= n && old < n - 1)
				sel = d < 0 ? 0 : n - 1; /* stop at the end before going around */
			jump_on = 1;
			jump_t = clock_ms();
			if (letters)
				show_toast("\ue003 Next letter");
			old = -1;
		}
		if (sel < 0 || sel >= n) {
			int row = screen == S_MUSIC ? folder_step(d) : -1;
			if (row >= 0) {
				top = 0;
				old = -1;
			}
			sel = row >= 0 ? row : d < 0 && screen != S_ASK ? n - 1 : 0; /* to a yes leads only VOL: M and Play in turn delete nothing */
		}
		if (across) /* what begins with this letter is in sight, too */
			top = sel < nent - ROWS ? sel : 0;
	}
	follow();
	if (sel == old)
		return;
	ui_scroll = 0;
	slide(0);
	if (old >= 0 && top == top_was && screen != S_STYLE && (screen != S_MUSIC || grid || nent > short_list[browse])) { /* else there is a cover to change, too */
		slide_step();
		if (screen == S_HOME) {
			draw(0, HDR_H); /* the name */
			draw(NAME_Y, 17); /* and that of the headphones */
		} else if (explained()) {
			draw(SAY_Y, LCD_H - SAY_Y);
		}
	} else {
		draw_screen();
	}
}

/* ---------- boot ---------- */

static FIL boot_img;

/* Without its picture: a new moon, a dark disc over a bright one */
AT_START static void scene_boot(void)
{
	g_grad(T->bg, T->bg2);
	for (int shine = 1; shine >= 0; shine--)
		g_lit(42, 38, 44, 44, 22, T->accent, shine);
	g_rrect(51, 32, 42, 42, 21, T->bg);
	g_text(&f_bold, 64 - g_width(&f_bold, os_name) / 2, 104, os_name, T->text);
}

AT_START static void scene_boot_img(void) { bmp_strip(&boot_img); }

/* The startup sound goes on while Home is already there, but not when there is something else to hear. */
static void chime_tick(void)
{
	if (chime_n >= 0 && !chime(req || open_app || open_air)) {
		apply_volume();
		if (req)
			guard_play_since(hand_t); /* the end of the sound has closed the speaker again */
	}
}

/* From the first line to Home */
AT_START static void start(void)
{
	wdt_arm();
	clock_start();
	tele.effort = (uint32_t)(uintptr_t)&effort;
#ifndef SIM
	crash_init(tele.crash);
#endif
	power_init();
	dark = alarm_start(); /* then it starts without a word */
	/* On the first start after an installation the boot program has just renewed its second copy of the
	 * system, and left a table changed: the built-in storage is usable only after another start. Once, and then not for that reason again. A lost
	 * table needs one, too, and with worn blocks among those for the tables another one. */
	nand_try(last_start() ? NAND_READS : trial_writes()); /* what it puts in order at the start it leaves half done if the power goes away, and the original system can't read that */
	nand_state = nand_init();
	nand_try(NAND_READS);
	int lost = nand_state == NAND_LOST, repaired = LAST->how == REPAIRED;
	uint32_t again = repaired ? LAST->fault[1] + 1 : 0;
	if (nand_state >= NAND_CHANGED && !trial_on && (lost ? again < NAND_STARTS : LAST->how != UPDATED && !repaired)) {
		REC->how = lost ? REPAIRED : UPDATED;
		REC->fault[1] = again;
		power_restart();
	}
	REC->soak = (uint32_t)(soak = trial_begin());
	CMU_DEVCLKEN |= 1; /* the DMA block, for the display, the cards and the sound */
	RMU_CTL |= 1;
	cpu_speed(MHZ_96);
	backlight_on(0); /* still on from the startup logo; the display is white while it starts */
	lcd_init();
	speed_start();
	style_init();
	gfx_paint(have_boot_art ? boot_strip : scene_boot, 0, LCD_H);
	uint32_t shown = clock_ms();
	for (int b = 1; !dark && b <= set.backlight; b++) { /* fade in */
		backlight_on((uint8_t)b);
		delay(45);
	}
	keys_init();
	nand_hurry = keys_down;
	wires_free();
	chip_off_start(); /* the radio's: a restart leaves it on */
	guard_init(); /* speaker gate closed before the DAC/PA power-up */
	audio_init();
	store_mount(OWN);
	vol = set.vol;
	card_start();
	if (app_load(APP_STEPS))
		app->close(); /* the counter begins */
	app_unload(); /* brings the wallpaper */
	if (play_name[0])
		home_sel = H_NOW; /* Play goes on where it stopped */
	apply_volume();
	if (!dark) {
		chime_start(LAST->how == UPDATED ? SND_INSTALLED : SND_START);
		if (style_picture(&boot_img, "1:/Style/boot.bmp")) {
			gfx_paint(scene_boot_img, 0, LCD_H);
			f_close(&boot_img);
		}
		while (clock_ms() - shown < 2200) {
			chime_tick();
			delay(1);
		}
		backlight_on(set.backlight);
	}
	if (set.bt_auto)
		bt_await();
	wake_t = clock_ms();
	battery_look();
	offered = dark || LAST->how != OFF; /* the cable may be what has switched it on */
	go_home();
}

void *main(void)
{
	uint32_t rec_t = 0;
	start();
	for (;;) {
		wdt_feed();
		chime_tick();
		if (open_app && screen != S_REC) {
			int which = open_app - 1;
			open_app = 0;
			if (app || app_under) /* else the row that has opened it is still to be returned to */
				app_quit();
			if (which != APP_MIC) {
				app_begin(which);
				light_up();
			} else if (!app_load(app_now = which)) {
				app_end("Can't open: try again");
			} else {
				screen = S_REC;
				rec_t = clock_ms();
				recapp_open();
			}
		}
		if (req) {
			run_player();
			continue;
		}
		if (open_air) {
			open_air = 0;
			air_open();
		}
		int k = keys_poll();
		if (screen == S_REC) { /* the recorder animates on its own, keys or not */
			recapp_background();
			bt_key(); /* a headset key means nothing here, and must not start the music later */
			if (open_app) /* an alarm: what was recorded is saved, and the recorder closed */
				k = KEY_BACK;
			else if (wake(k))
				k = KEY_NONE;
			if (k == KEY_POWER)
				do_power();
			else if (k == KEY_VOLUP || k == KEY_VOLDN)
				;
			else if (k != KEY_NONE && !recapp_key(k)) {
				sleep_t += clock_ms() - rec_t; /* the sleep timer stood still, as the title line showed */
				app_end(0);
			} else {
				recapp_pump();
				if (k == KEY_NONE)
					delay(1);
			}
			continue;
		}
		if (k != KEY_NONE && remote) { /* for the radio, or for music that has ended meanwhile */
			if (on_air)
				air_key(k);
			else if (screen == S_APP && app->alone && !app->key(k))
				app_end(0);
			remote = k = KEY_NONE;
		}
		const struct app *was = app;
		air_tick();
		ticks();
		if (k == KEY_NONE || open_app || app != was) /* a key for a program that is closed by now is not for the list */
			delay(1);
		else if (!wake(k)) {
			if (k == KEY_POWER)
				do_power();
			else
				ui_key(k);
		}
	}
}
