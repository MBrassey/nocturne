/* Copy files: at a computer the player is two drives, its own storage and the card (usbdisk.c). This shows what goes on between them,
 * says when the cable may come out, and afterwards the storages are read afresh. */
#include "alarm.h"
#include "app.h"
#include "fileui.h"
#include "library.h"
#include "load.h"
#include "nand.h"
#include "powermenu.h"
#include "sd.h"
#include "settings.h"
#include "usbalarm.h"
#include "usbdev.h"
#include "usbdisk.h"

/* What is on show. Up to STAYS somebody has to answer; the others follow what happens at the cable. */
enum { WAYS, STEPS, STAYS, PLUG, SEARCH, NOBODY, READY, TAKES, GIVES, FAILS, EJECT, UNPLUG, SAVES, UNPLUGGED, TORN };
static uint8_t page, begun, was_in, met, let_go; /* met: a computer has used it. let_go: it does not any more */
static uint8_t can_ring;                    /* what an alarm needs is in memory: usbalarm.c */
static uint32_t page_t, cable_t, seen_t;    /* when the page came up, the cable went in or out, and a computer was there last */
static uint32_t rest_t, awake_t;            /* when nothing went over the cable last, and when the computer was awake last */
static uint32_t rested, lit;                /* sectors that it had written when it rested last, and when that lit the screen up */
static uint32_t light_t, figures_t, counted; /* when each was drawn last, and the sectors that had gone by then */
static uint32_t use_t, end_t;               /* when a program on the computer had a use for it last, and when the drives could not go yet */
static int light, phase;                    /* how bright it is on the line, 0 to 16, and how far it has come */
static struct { uint32_t sum, rate; uint8_t can, served; } now_on; /* what the words on show are about: sectors, bytes a second, OWN_CAN to CARD_IN, USB_SERVED */

enum { TICK_MS = 25, LIGHT_MS = 50, FIGURES_MS = 500, QUIET_MS = 1500, LONG_MS = 2000, FIND_MS = 6000, GRACE_MS = 1200, PATIENCE_MS = 300000,
	ALONE_MS = 30000, LAST_MS = 100 };
enum { SOME = 512 }; /* sectors: what a computer writes just because there is a drive is less */
enum { LINE_X = 35, LINE_Y = 45, LINE_W = 38, APART = 14, HEAD_Y = 75 };
static const char stay[] = "Leave the cable in", not_all[] = "Not all saved";

#ifdef SIM
void sim_kept(void); /* sim/pcdisk.c: is everything there that the computer believes to be written? */
#endif
enum { OWN_CAN = 1, OWN_IN = 2, CARD_CAN = 4, CARD_IN = 8 };

static int copied(void) { return traffic.taken >= SOME; }

/* Which drives are there, and which of them can be written? */
static uint8_t can(void)
{
	int is = 0;
	for (int i = 0; i < DRIVES; i++)
		is |= (drives[i].all ? drives[i].locked ? OWN_IN : OWN_IN | OWN_CAN : 0) << 2 * i;
	return (uint8_t)is;
}

/* Is one of them in use, or, with `written`, may the computer still have something for it? */
static int in_use(int written)
{
	for (const struct drive *d = drives; d < drives + DRIVES; d++)
		if (d->all && !d->out && (d->open || (d->held && !written)))
			return 1;
	return 0;
}

/* The computer has ejected all there is. */
static int all_out(void)
{
	for (const struct drive *d = drives; d < drives + DRIVES; d++)
		if (d->all && !d->out)
			return 0;
	return 1;
}

/* 1.42 GB: finer than usual, so that it is seen to grow */
static char *sum_text(char *s, uint32_t sectors)
{
	uint32_t n = (uint32_t)((uint64_t)sectors * 512 / 10000000);
	if (n < 100) {
		amount(s, (uint64_t)sectors * 512);
		return s;
	}
	num_str(s, n / 100);
	char *p = s + strlen(s);
	*p++ = '.';
	*p++ = (char)('0' + n / 10 % 10);
	*p++ = (char)('0' + n % 10);
	strcpy(p, " GB");
	return s;
}

/* ---------- what is on show ---------- */

/* Something with a line of two pixels around it that shines like all large signs, or, asleep, is pale */
static void frame(int x, int y, int w, int h, int r, int on)
{
	if (on)
		g_lit(x, y, w, h, r, T->accent, 1);
	g_lit(x, y, w, h, r, on ? T->accent : g_mix(T->bg, T->dim, 9), 0);
	g_rrect(x + 2, y + 2, w - 4, h - 4, r - 2, T->bg);
}

/* The player, the computer, and light on the line between them while something goes along it. On the computer's display is what comes next */
static void picture(void)
{
	int out = page == PLUG || page >= SAVES, on = page >= READY && !out, x, k;
	if (!g_hit(22 - GLOW, 48 + 2 * GLOW))
		return;
	frame(7, 22, 28, 48, 6, 1);
	g_lit(12, 27, 18, 18, 3, T->accent, 0);
	g_icon(&s_note, 21 - s_note.w / 2, 36 - s_note.h / 2, T->sel_text);
	ring(20, 57, 8, 2, 4096, 0, T->accent, T->accent);
	frame(73, 26, 42, 32, 4, on);
	g_lit(67, 60, 54, 4, 2, on ? T->accent : g_mix(T->bg, T->dim, 9), 0);
	if (page == EJECT && !USB_SERVED) { /* the sign that computers have for it */
		for (k = 0; k < 9; k++)
			g_rect(93 - k, 33 + k, 2 * k + 1, 1, T->glow);
		g_rect(85, 45, 17, 3, T->glow);
	} else if (page == NOBODY || page == FAILS) {
		g_text(&f_bold, on ? 92 : 90, 33, on ? "!" : "?", on ? T->rec : T->dim);
	} else if (on) {
		g_large(page == UNPLUG ? &s_check : &s_folder, 83, 31, 22, T->accent);
	}
	for (x = 0; x < LINE_W; x++) {
		k = (x + phase) % APART - APART / 2;
		k = APART / 2 - (k < 0 ? -k : k);
		if (!out)
			g_rect(LINE_X + x, LINE_Y, 1, 3, g_mix(on ? g_mix(T->line, T->accent, 6) : T->line, T->glow, k * light / (APART / 2)));
		else if (x < 9 || x >= LINE_W - 9) /* two ends of a cable */
			g_rect(LINE_X + x, LINE_Y, 1, 3, page == TORN ? T->rec : T->dim);
	}
}

/* What goes on, a figure or a hint, and what to do */
static void words(void)
{
	static const struct { const char *head, *text; } says[] = { [PLUG] = { "Plug it in", "Connect the player to the computer" },
		[SEARCH] = { "One moment", "Looking for the computer" }, [NOBODY] = { "No computer", "Some cables only charge: try another" },
		[READY] = { "Connected", "You can only copy from the player" }, [TAKES] = { "Copying", stay }, [GIVES] = { "Reading", stay },
		[FAILS] = { not_all, "Reconnect the player and copy the last files again" },
		[EJECT] = { "Almost done", "Eject the player on the computer, then unplug it" }, [UNPLUG] = { "Unplug now", "Everything is saved" },
		[SAVES] = { "One moment", "The last files are being saved" }, [UNPLUGGED] = { "Unplugged", "Next time, eject the player first" },
		[TORN] = { "Too early", "The cable came out. Copy the last file once more" } };
	static const char *const to[KINDS] = { "Copy songs to the folder Music", "Copy photos to the folder Photos", "Copy videos to the folder Videos",
		"Copy books to the folder Books" };
	int what = page == TORN && traffic.failed ? FAILS : page;
	const char *head = says[what].head, *text = says[what].text, *more = 0;
	int moves = page == TAKES || page == GIVES, y;
	char s[32];
	append(sum_text(s, now_on.sum), moves ? ", " : " copied");
	if (page == READY) {
		more = now_on.can == (OWN_IN | OWN_CAN | CARD_IN) ? "The card is locked" : now_on.can == (OWN_IN | CARD_IN | CARD_CAN) ? "Use the SD card" : 0;
		text = USB_SERVED ? "The computer is copying" : now_on.can & (OWN_CAN | CARD_CAN) ? to[browse] : text;
	} else if (page == EJECT) {
		head = now_on.sum >= SOME ? s : head;
		text = USB_SERVED ? "The computer says when it is done" : text; /* a program there does the rest */
	} else if (moves) {
		amount(s + strlen(s), now_on.rate);
		more = append(s, "/s");
	} else if (page == UNPLUG && now_on.sum >= SOME) {
		more = s;
	}
	ui_center(HEAD_Y, &f_bold, head, what == TORN || what == FAILS ? T->rec : T->text);
	y = HEAD_Y + 18 + (3 - ui_lines(0, text, -1) - !!more) * 4; /* there is room for three lines */
	if (more)
		ui_center(y, &f_body, more, T->text), y += 16;
	ui_lines(y, text, T->dim);
}

static void scene_question(void)
{
	static const char *const answers[][3] = { [WAYS] = { "Original system", "From the player", "Back" }, [STEPS] = { "No, stay here", "Yes, go there" },
		[STAYS] = { "Go on", "Stop anyway" } };
	static const char *const step[] = { "1  Charge & transfer", "2  Copy your files", "3  Unplug the cable", "4  Switch off and on" };
	if (page == STEPS)
		for (int i = 0; i < 4; i++)
			g_text(&f_body, 6, 25 + i * 21, step[i], T->text);
	else if (page == WAYS)
		ui_lines(31, "Insert an SD card, or copy with the original system", T->text);
	else
		ui_page(34, &i_usb, "Still in use", "Eject it first, or files may get lost");
	scene_answers(answers[page]);
}

static void scene(void)
{
	g_grad(T->bg, T->bg2);
	if (alarm_rings == RINGS_NOW) {
		alarm_scene();
		words();
		return;
	}
	ui_status(page == STEPS ? "Original system" : "Copy files", T->dim);
	if (page <= STAYS) {
		scene_question();
		return;
	}
	picture();
	words();
	if (page >= UNPLUGGED)
		ui_button(-3, KEY_Y, &k_play, "OK");
	else if (begun)
		ui_button(3, KEY_Y, &k_back, page < READY ? "Not now" : page == UNPLUG ? "Keep charging" : "Stop");
}

static void show(int p)
{
	if (p <= STAYS)
		ui_scroll = sel = glide = 0; /* what changes nothing lies in the light first */
	rows = p == WAYS ? 3 : 2;
	safe = p == WAYS ? 2 : 0;
	page = (uint8_t)p;
	page_t = clock_ms();
	now_on.sum = page == GIVES ? traffic.given : traffic.taken;
	now_on.can = can();
	now_on.served = USB_SERVED;
	app_draw(0, LCD_H);
}

/* ---------- what happens ---------- */

#ifdef SIM
int sim_part(void); /* 0 = it cannot be read */
#define LOAD(name, to, room) ((void)(name), sim_part())
#else
extern uint8_t usb_alarm_part[], __usb_alarm_most[]; /* link.ld */
#define LOAD load
#endif

/* What happens only when it begins and when it ends: usbdisk.h */
static uint32_t rest_of_it(void) { return LOAD("NOCCOPY0APP", strip, sizeof(strip)); }

BEGINS static void begins(void)
{
	BEGINS_CONST static const char file[] = "NOCCOPY1APP";
	stores = 0; /* nobody else touches them now, not even through a file that is still open, and settings stay in the clock's registers */
	disk_forget(OWN);
	disk_forget(CARD);
	usb_begin();
	begun = 1;
	can_ring = LOAD(file, usb_alarm_part, (uint32_t)__usb_alarm_most) != 0;
	was_in = (uint8_t)usb_powered();
	cable_t = seen_t = use_t = clock_ms();
}

static void begin(void)
{
	app_busy = APP_OVER;
	if (!rest_of_it()) {
		app_say("Can't open: try again");
		return;
	}
	begins();
	app_busy = 2;
	show(was_in ? SEARCH : PLUG);
	app_awake(); /* a computer may ask in the dark */
}

/* An alarm that rings only once has done so here. The Clock's file has to know it as well, or an empty battery would bring it back. */
BEGINS static void alarm_told(void)
{
	BEGINS_CONST static const char file[] = CLOCK_FILE;
	static FIL f;
	uint16_t bits;
	UINT n;
	const char *path = own_file(file);
	if (!path || f_open(&f, path, FA_READ | FA_WRITE) != FR_OK)
		return;
	if (f_lseek(&f, KEPT_BITS) == FR_OK && f_read(&f, &bits, 2, &n) == FR_OK && n == 2 && f_lseek(&f, KEPT_BITS) == FR_OK) {
		bits = (uint16_t)((bits & ~KEPT_ON) | (REG(CLOCK_CTL) & 2 ? KEPT_ON : 0));
		f_write(&f, &bits, 2, &n);
	}
	f_close(&f);
}

/* Something is at the other end of the cable. */
static int plugged(uint32_t now)
{
	int rests = !traffic.busy && now - traffic.t >= QUIET_MS, wrote = now - traffic.taken_t < QUIET_MS || (traffic.busy && traffic.t == traffic.taken_t);
	if (traffic.back_t)
		seen_t = now;
	if (!traffic.there) { /* a computer may begin afresh at any time: that is not worth a word */
		rest_t = now;
		return page == UNPLUG || (page >= READY && page < UNPLUG && now - seen_t < FIND_MS) ? page : now - seen_t < FIND_MS ? SEARCH : NOBODY;
	}
	met = 1;
	seen_t = now;
	if (!traffic.asleep)
		awake_t = now;
	let_go = (!in_use(0) && rests) || all_out() || now - awake_t > LONG_MS; /* before it sleeps it writes down all it has */
	if (traffic.failed)
		return FAILS;
	if (!wrote)
		rested = traffic.taken;
	else if (traffic.taken - rested >= SOME)
		return TAKES;
	if (wrote || rests)
		rest_t = now;
	else if (now - rest_t > LONG_MS)
		return GIVES;
	return !copied() && !drives[OWN_DRIVE].out && !drives[CARD_DRIVE].out ? READY : let_go && !USB_SERVED ? UNPLUG : EJECT;
}

/* A program on the computer does it all, and nobody may be at the player: the drives go as soon as it says so, or everything is ejected, or
 * nobody has used them for a while. */
static int returns(uint32_t now)
{
	if (in_use(0) || traffic.busy || now - traffic.t < QUIET_MS || usb_wish != USB_SERVES)
		use_t = now;
	return was_in && USB_SERVED && (usb_wish == USB_BACK || all_out() || now - use_t > ALONE_MS);
}

static int happens(uint32_t now)
{
	int in = usb_powered();
	if (in != was_in) {
		was_in = (uint8_t)in;
		cable_t = seen_t = now;
		if (in && page == TORN) /* it begins once more, and so does what is counted */
			traffic.taken = traffic.given = traffic.failed = 0, rested = lit = counted = 0;
	}
	if (in)
		return plugged(now);
	if (traffic.failed || traffic.torn || (copied() && in_use(1) && cable_t - traffic.taken_t < LONG_MS))
		return TORN;
	return traffic.busy ? SAVES : in_use(1) && !let_go ? UNPLUGGED : met ? page : PLUG;
}

/* The light goes along with the data, comes up and fades out. */
static void shine(uint32_t now)
{
	int was = light;
	if (now - light_t < LIGHT_MS)
		return;
	light_t = now;
	light += page == SEARCH || (traffic.there && now - traffic.t < 300) ? 4 : -2;
	light = light < 0 ? 0 : light > 16 ? 16 : light;
	int here = page == TAKES || (page >= READY && page != GIVES && traffic.t == traffic.taken_t); /* to the player */
	phase = (phase + (here ? 2 : APART - 2)) % APART;
	if (light || was)
		app_draw(LINE_Y, 3);
}

static void figures(uint32_t now)
{
	uint32_t past = now - figures_t, all = traffic.taken + traffic.given;
	if (past < FIGURES_MS)
		return;
	uint32_t is = (uint32_t)((uint64_t)(all - counted) * 512000 / past);
	now_on.rate = now_on.rate ? (now_on.rate * 3 + is) / 4 : is;
	counted = all;
	figures_t = now;
	if (page == TAKES || page == GIVES || (page >= READY && page <= UNPLUG && (now_on.sum != traffic.taken || now_on.can != can()))) {
		now_on.sum = page == GIVES ? traffic.given : traffic.taken;
		now_on.can = can();
		app_draw(HEAD_Y, KEY_Y - HEAD_Y);
	}
}

/* Is there anything to be written, or does a program on the computer want the drives, whatever they are? */
static int wanted(void) { return USB_SERVED || nand_writable() || (HAS(CARD) && !sd_locked); }

static void tick(void)
{
	uint32_t t = clock_ms(), now, patience;
	if (page <= STAYS)
		answer_tick();
	if (!begun) {
		if (wanted()) /* a card has just been put in, or a computer asks */
			begin();
		return;
	}
	usb_alone(0);
	while (usb_work() && clock_ms() - t < TICK_MS)
		;
	now = clock_ms();
	app_busy = traffic.busy || now - traffic.t < 30000 ? 2 : can_ring ? 3 : 1; /* what a computer keeps back is written by then */
	if (can_ring && alarm_tick()) {
		if (page == STAYS) /* there is no answer then */
			page = READY;
		app_draw(0, LCD_H);
	}
	if (!returns(now))
		end_t = now;
	else if (now - end_t > LAST_MS) /* the computer has its last answer */
		app_busy = APP_OVER;
	int p = happens(now);
	if (end_t != now || (page == STAYS && was_in && !let_go))
		return;
	if (p != page || now_on.served != USB_SERVED) {
		show(p);
		if (p == FAILS)
			app_awake();
	}
	if (copied())
		app_row.back = 0; /* also if it was opened in the settings: there is something new in Music */
	if (p >= EJECT && traffic.taken - lit >= SOME && (!was_in || now - traffic.taken_t > 4000)) {
		lit = traffic.taken;
		app_awake();
	}
	if (!alarm_rings)
		shine(now);
	figures(now);
	patience = p == PLUG || p == NOBODY || p == TORN ? PATIENCE_MS : p == UNPLUGGED ? 8000 : was_in || traffic.busy ? ~0u : GRACE_MS;
	if (now - page_t > patience && now - cable_t > patience)
		app_busy = APP_OVER;
}

static int open(void)
{
	if (wanted())
		begin();
	else
		show(WAYS);
	return 1;
}

static int key(int k)
{
	int back = k == KEY_BACK || k == KEY_PREV, row;
	if (k == KEY_POWER && begun) /* the computer does not have to wait while that menu is open */
		usb_alone(1);
	if ((alarm_rings && alarm_key()) || k == KEY_POWER)
		return 1;
	if (page > STAYS) {
		if (page >= UNPLUGGED)
			return !back && k != KEY_PLAY;
		if (back && traffic.there && !let_go) {
			show(STAYS);
			return 1;
		}
		return !back;
	}
	/* Only Play leads to the original system: Next is also what turns the pages of a book. And only VOL leads to a yes. */
	if ((k == KEY_NEXT && page < STAYS) || (k == KEY_MENU && page > WAYS))
		return 1;
	row = answer_key(k);
	if (row == -1)
		return 1;
	if (page == STAYS) {
		if (row == 1)
			return 0;
		page = READY;
		show(happens(clock_ms()));
	} else if (page == STEPS) {
		if (row == 1) {
			settings_save();
			power_leave(0);
		}
		show(WAYS);
	} else if (row == 1) {
		begin();
	} else if (row) {
		return 0;
	} else {
		show(STEPS);
	}
	return 1;
}

/* All that came is written, and the storages are read afresh: a computer may have changed anything. */
static void close(void)
{
	if (!begun)
		return;
	begun = 0;
	if (can_ring)
		alarm_close();
	if (traffic.taken)
		show(SAVES);
	usb_end();
#ifdef SIM
	sim_kept();
#endif
	if (traffic.failed)
		app_say(not_all);
	store_mount(OWN);
	card_start();
	if (alarm_rang && rest_of_it())
		alarm_told();
}

APP_HEAD app_usb = { APP_MAGIC, open, scene, key, tick, close, 1, 0, 0 };
