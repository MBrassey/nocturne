/* Settings > System > This player: what it is, and how it is at this moment. One page: a body that turns as fast as the processor works, and round it a
 * ring of five parts, each as full as what it stands for. The chosen one lies at the bottom, beside its words; M and VOL turn the ring. All of it is
 * looked at, nothing is changed, so nothing can be done wrong here. See docs/dev/system.md. */
#include <string.h>
#include "app.h"
#include "ui.h"
#include "keys.h"
#include "hw.h"
#include "crash.h"
#include "library.h"
#include "audio.h"
#include "sd.h"
#include "nand.h"
#include "bt.h"
#include "fs.h"
#include "storesay.h"
#include "style.h"
#include "lang.h"
#include "solid.h"

enum { POWER, INSIDE, INSERTED, WORKS, RUNS, PARTS };
#define APART (65536 / PARTS)

/* What is known, as it was at the last look: all pieces of a picture tell the same */
static struct { int full; const char *name; char says[TR_ROOM]; } known[PARTS]; /* full: so much of 1024 */
static int seen[PARTS];  /* ..and how much of that is on show: it flows there */
static int broad[PARTS]; /* the chosen one is broader: 256 = all of it */
static uint8_t at;       /* the chosen one */
static int turn;         /* the ring still has to turn so far until that is at the bottom; 65536 is all the way round */
static int work;         /* the processor: so much of 1024 of the time */
static int spin;         /* how far the body has turned */
static int hint;         /* M and VOL beside the chosen part, for whoever has just come: so bright, 16 = all of it */
static uint8_t knows;    /* a button was pressed: they are not needed any more */
static uint32_t moment, born;

static int ease(int t, int from, int to) /* 0 to 1024 between these two moments: slow, quick, slow */
{
	t = t < from ? 0 : t > to ? 1024 : (t - from) * 1024 / (to - from);
	return (t * t >> 10) * (3072 - 2 * t) >> 10;
}

/* clockwise from the top, 65536 is a turn */
static int angle(int x, int y)
{
	int a = __builtin_abs(x), b = __builtin_abs(y), t = (a < b ? a : b) * 1024 / ((a < b ? b : a) + 1);
	t = t * (8192 + (2845 * (1024 - t) >> 10)) >> 10;
	t = a < b ? t : 16384 - t;
	t = y > 0 ? 32768 - t : t;
	return x < 0 ? 65536 - t : t;
}

/* ---------- what is known ---------- */

/* speed.c counts how long the processor rests, and begins anew when it has seen enough. So what counts here is what has come to that since the last
 * look, and all looks of about a second together: neither the number nor the body jumps. again: nobody has looked for a while */
static void look_at_work(int again)
{
	static uint32_t start, from, rest;
	uint32_t now = cycles(), gone = now - from, rested = effort.time[RESTING] - rest;
	if (again || start != effort.from) {
		start = effort.from;
		from = again ? now : start;
		rest = again ? effort.time[RESTING] : 0;
		return;
	}
	if (gone < 100 * CYCLES_PER_MS)
		return;
	work += ((rested < gone ? 1024 - (int)(rested / (gone >> 10)) : 0) - work) / 8;
	from = now;
	rest += rested;
}

static void look_at_store(int part, int store)
{
	int room = HAS(store) ? free_mb(&store_fs[store]) : -1;
	known[part].name = store == OWN ? "Built-in" : "SD card";
	known[part].full = 0;
	if (HAS(store) && store_free(store, room, known[part].says))
		known[part].full = 1024 - (int)((uint32_t)room / 64 * 1024 / (disk_mb(store) / 64 + 1));
	else
		store_word(store, known[part].says);
}

/* Something has gone wrong since it was switched on: sound that came too late or not at all, a card or a storage that refused something, a display that
 * the processor has to feed by hand. Or something is wrong right now: a storage says "Error" on this very page, or Bluetooth does not answer. Whatever was
 * before the start nobody knows here, so nothing is said of it. If the storage only waits for the battery to be charged, that is no fault */
static int at_fault(void)
{
	int shut = nand_closed();
	return audio_underruns || audio_timeouts || sd_errors || REC->by_hand || nand_state || card_bad || bt_state == BT_ERROR || shut < 0
		|| (shut && !battery_weak());
}

static void look(void)
{
	char s[TR_ROOM], h[12];
	int level = battery_now >> 1, charges = battery_now & 1;
	uint32_t mins = clock_ms() / 60000;
	known[POWER].full = level * 1024 / 5;
	known[POWER].name = charges && level < 5 ? "Charging" : "Battery";
	num_str(known[POWER].says, (uint32_t)level * 20);
	strcpy(known[POWER].says + strlen(known[POWER].says), "%");
	if (level >= 5)
		strcpy(known[POWER].says, tr("Full"));
	look_at_store(INSIDE, OWN);
	look_at_store(INSERTED, CARD);
	known[WORKS].full = work;
	known[WORKS].name = "Processor";
	num_str(h, (uint32_t)(work * 100 + 512) / 1024);
	tr_put(s, "_% at _ MHz", h);
	num_str(h, effort.speed * 48u);
	tr_put(known[WORKS].says, s, h);
	known[RUNS].full = (int)(mins % 60 * 1024 / 60);
	known[RUNS].name = at_fault() ? "Running for" : "No fault for";
	if (mins < 60) {
		tr_num(known[RUNS].says, "_ min", mins);
	} else {
		num_str(h, mins / 60);
		tr_put(s, "_ h _ min", h);
		num_str(h, mins % 60);
		tr_put(known[RUNS].says, s, h);
	}
}

/* ---------- the picture ---------- */

enum { CX = 64, CY = 64, BODY = 22, RADIUS = 42 * 16, NARROW = 30, SHINE = 72, REACH = 50, NAME_Y = 111, SAYS_Y = 125 };
enum { EACH = RADIUS * 2 * 355 / 113 / PARTS, LONG = EACH / 2 - 40 }; /* so much of the ring is a part's; and how far its light goes from its middle */

/* Where the middle of part i is, clockwise from the top. The next one lies to the right of the chosen one, so what grows in each does so from left to right
 * where it can be read */
static int place(int i) { return 32768 - (i - at) * APART + turn; }

/* Only what is broad has light around it. So most points need no more than a look at where they are: whether they are on the thin line, or near what is
 * broad, which reaches less than 45 degrees to each side */
static void ring(void)
{
	enum { WIDE = 130, SLIM = NARROW + 10, NEAR = (RADIUS - WIDE) * 7 / 10 * 16384 };
	uint16_t dim = g_mix(T->bg2, T->accent, 4), lit = g_mix(T->bg2, T->accent, 11), low = T->rec;
	int east[PARTS], south[PARTS], n = 0; /* the way to each that is broad: one, and some more while the ring turns */
	for (int i = 0; i < PARTS; i++)
		if (broad[i] > 2) {
			east[n] = sine(place(i));
			south[n++] = -sine(place(i) + 16384);
		}
	for (int y = -REACH; y < REACH; y++) {
		uint16_t *p = g_line(CY + y);
		for (int x = -REACH; p && x < REACH; x++) {
			int u = x * 16 + 8, v = y * 16 + 8, d = u * u + v * v;
			if (d < (RADIUS - WIDE) * (RADIUS - WIDE) || d > (RADIUS + WIDE) * (RADIUS + WIDE))
				continue;
			if (d < (RADIUS - SLIM) * (RADIUS - SLIM) || d > (RADIUS + SLIM) * (RADIUS + SLIM)) {
				int i = 0;
				while (i < n && u * east[i] + v * south[i] < NEAR)
					i++;
				if (i == n)
					continue;
			}
			int way = (int)((uint32_t)(place(0) + APART / 2 - angle(u, v)) & 65535) * PARTS, i = way >> 16; /* which part, and how far from its left end */
			int along = (((way & 65535) - 32768) >> 4) * EACH >> 12, over = __builtin_abs(along) - LONG;
			int off = __builtin_abs((int)g_root((float)d) - RADIUS);
			int half = NARROW + (broad[i] * 26 >> 8);
			if (over > 0)
				off = (int)g_root((float)(off * off + over * over));
			off -= half;
			uint16_t *to = &p[CX + x];
			int on = -LONG - half + (2 * (LONG + half) * seen[i] >> 10) - along + 8;
			on = on < 0 || !seen[i] ? 0 : on > 16 ? 16 : on;
			if (on && off > 0 && broad[i] && off < SHINE)
				*to = g_fine(*to, T->accent, (SHINE - off) * (SHINE - off) * on / 16 * broad[i] / 256 / 44, x, y);
			if (off >= 8)
				continue;
			uint16_t is = g_mix(dim, T->accent, broad[i] / 80);
			if (on)
				is = g_mix(is, g_fine(i == POWER && known[POWER].full < 300 ? low : lit, T->text, broad[i] * (96 + (over + LONG) * 96 / LONG) >> 8, x, y), on);
			*to = g_mix(*to, is, off < -8 ? 16 : 8 - off);
		}
	}
}

static void scene(void)
{
	static const struct icon *const sign[PARTS] = { &s_bolt, &s_player, &s_card, &s_speed, &s_clock };
	int age = (int)(moment - born), grown = ease(age, 0, 700);
	char s[24];
	strcpy(s, os_name);
	strcpy(s + strlen(s), " ");
	strcpy(s + strlen(s), os_version);
	g_grad(T->bg, T->bg2);
	ui_status(s, T->dim);
	solid(TESSERACT, CX * 16, CY * 16, 19 * 16 * grown >> 10, spin & 65535, 2600, 0, 16);
	ring();
	for (int i = 0; i < PARTS; i++) {
		int t = place(i), r = RADIUS - 13 * 16;
		int x = CX + (r * sine(t) >> 18) - sign[i]->w / 2, y = CY - (r * sine(t + 16384) >> 18) - sign[i]->h / 2;
		g_icon(sign[i], x, y, g_mix(g_mix(T->bg2, T->accent, 9), T->text, broad[i] / 20));
	}
	for (int i = 0; i < 2 && hint; i++) { /* each lies on the side from where it brings the next part */
		const struct icon *key = i ? &k_vol : &k_menu;
		int x = i ? LCD_W - 8 - 17 : 8, y = NAME_Y - 19;
		uint16_t under = g_mix(T->bg, T->bg2, 10);
		g_icon(&k_ring, x, y, g_mix(under, T->accent, hint));
		g_icon(key, x + 8 - key->w / 2, y + 8 - key->h / 2, g_mix(under, T->text, hint));
	}
	ui_center(NAME_Y, &f_body, known[at].name, T->dim);
	ui_center(SAYS_Y, &f_body, known[at].says, T->text);
	int waits = NEW_WAITS;
	const char *leads = waits ? "New version" : "Version"; /* as the page behind it is called then */
	int end = ui_button(waits ? (LCD_W - 30 - g_width(&f_body, leads)) / 2 : 0, KEY_Y, &k_play, leads);
	FIT(&f_body, leads, LCD_W - 34);
	if (waits)
		ui_point(end + 8, KEY_Y + 9);
}

static int open(void)
{
	born = moment = clock_ms();
	broad[POWER] = 256;
	look();
	return 1;
}

static int key(int k)
{
	int way = k == KEY_DOWN || k == KEY_NEXT ? 1 : k == KEY_MENU || k == KEY_PREV ? -1 : 0;
	if (k == KEY_PLAY)
		app_next = NEXT_APPS(APP_UPDATE, APP_ABOUT);
	if (!way)
		return 0;
	at = (uint8_t)((at + PARTS + way) % PARTS);
	turn -= way * APART;
	hint = 0;
	knows = 1;
	app_draw(0, LCD_H);
	return 1;
}

/* The body turns 20 times a second, and that is nearly all that has to be drawn. The ring only follows when that is to be seen: a pixel of it is 20 of 1024 */
static void tick(void)
{
	static uint32_t t, looked;
	static uint8_t moves;
	uint32_t ms = clock_ms();
	int gone = (int)(ms - t);
	look_at_work(gone > 500); /* the display was dark, or something lay over this page */
	if (gone < 40)
		return;
	gone = gone > 100 ? 100 : gone;
	t = moment = ms;
	spin += gone * (6 + (work * 60 >> 10));
	turn = turn * 60 / (gone + 60);
	int far = moves ? 3 : 14, still = !turn;
	for (int i = 0; i < PARTS; i++) {
		int to = (known[i].full * ease((int)(ms - born), 200, 1000) >> 10) - seen[i], wider = (i == at) * 256 - broad[i];
		still &= __builtin_abs(to) <= far && __builtin_abs(wider) < 3;
		seen[i] += to * gone / (gone + 120);
		broad[i] += wider * gone / (gone + 70);
	}
	moves = !still;
	if (ms - looked > 500) {
		looked = ms;
		look();
		app_draw(NAME_Y, KEY_Y - NAME_Y);
	}
	int was = hint, age = (int)(ms - born);
	hint = knows ? 0 : (ease(age, 200, 500) - ease(age, 2000, 2300)) >> 6;
	int rows = moves || was || hint || age < 1000 ? REACH : BODY;
	app_draw(CY - rows, 2 * rows);
}

APP_HEAD app_about = { APP_MAGIC, open, scene, key, tick, 0, 0, 0, 0 };
