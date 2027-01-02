/* Copy files: at a computer the player is two drives, its own storage and the card (usbdisk.c). This shows what goes on between them,
 * says when the cable may come out, and afterwards the storages are read afresh. */
#include "alarm.h"
#include "app.h"
#include "fileui.h"
#include "keys.h"
#include "library.h"
#include "load.h"
#include "usbalarm.h"
#include "usbdev.h"
#include "usbdisk.h"
#include "fed.h"
#define feed_well() ((void)0) /* nothing plays here */
#define TABLE_CODE BEGINS
#define TABLE_CONST BEGINS_CONST
#include "alarms.h"

/* What is on show. STAYS is a question; the others follow what happens at the cable. */
enum { STAYS, PLUG, SEARCH, NOBODY, READY, TAKES, GIVES, FAILS, EJECT, UNPLUG, SAVES, UNPLUGGED, TORN };
static uint8_t page, begun, was_in, met, let_go; /* met: a computer has used it. let_go: it does not any more */
struct ahead ahead[AHEAD];
static uint32_t page_t, cable_t, seen_t;    /* when the page came up, the cable went in or out, and a computer was there last */
static uint32_t rest_t, awake_t;            /* when nothing went over the cable last, and when the computer was awake last */
static uint32_t rested, lit;                /* sectors that it had written when it rested last, and when that lit the screen up */
static uint32_t light_t, figures_t, counted; /* when each was drawn last, and the sectors that had gone by then */
static uint32_t use_t, end_t;               /* when a program on the computer had a use for it last, and when the drives could not go yet */
static int light, phase;                    /* how bright it is on the line, 0 to 16, and how far it has come */
static uint8_t cut;                         /* 1 << d: the computer was gone at some time while it still had something for this drive, or may have had */
/* What the words on show are about: sectors, bytes a second (0: not measured yet), OWN_CAN to CARD_IN, USB_SERVED */
static struct { uint32_t sum, rate; uint8_t can, served; } now_on;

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
	char b[16], *p;
	if (n < 100) {
		amount(s, (uint64_t)sectors * 512);
		return s;
	}
	num_str(b, n);
	p = b + strlen(b) - 2;
	memmove(p + 1, p, 3);
	*p = '.';
	tr_put(s, "_ GB", b);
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
	if (page == EJECT && !now_on.served) { /* the sign that computers have for it */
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
	static const struct { const char *head, *text; } says[] = { [PLUG] = { "Plug it in", "" }, [SEARCH] = { "One moment", "" },
		[NOBODY] = { "No computer", "Some cables only charge: try another" },
		[READY] = { "Connected", "The computer is copying" }, [TAKES] = { "Copying", stay }, [GIVES] = { "Reading", stay },
		[FAILS] = { not_all, "Reconnect the player and copy the last files again" },
		[EJECT] = { "Almost done", "Eject the player on the computer, then unplug it" }, [UNPLUG] = { "Unplug now", "Everything is saved" },
		[SAVES] = { "One moment", "The last files are being saved" }, [UNPLUGGED] = { "Unplugged", "Next time, eject the player first" },
		[TORN] = { "Too early", "The cable came out. Copy the last file once more" } };
	static const char *const to[KINDS] = { "Copy songs to the folder Music", "Copy photos to the folder Photos", "Copy videos to the folder Videos",
		"Copy books to the folder Books" };
	int what = page == TORN && (traffic.failed || traffic.stands) ? FAILS : page; /* it was not too early if nothing had come any more */
	const char *head = says[what].head, *text = says[what].text, *more = 0;
	int moves = page == TAKES || page == GIVES, y, below = 0; /* "Player or SD card" says where: it comes after what to do */
	char s[2 * TR_ROOM], b[TR_ROOM];
	tr_put(s, "_ copied", sum_text(b, now_on.sum));
	if (page == READY && !now_on.served) {
		int own = now_on.can & (OWN_IN | OWN_CAN), card = now_on.can & (CARD_IN | CARD_CAN);
		more = card == CARD_IN ? "The card is locked" : !card || !own ? 0 : own == OWN_IN ? "Use the SD card" : "Player or SD card";
		below = card & CARD_CAN && own & OWN_CAN;
		text = now_on.can & (OWN_CAN | CARD_CAN) ? to[browse] : now_on.can ? "You can only copy from the player" : "Insert an SD card to copy files to it";
	} else if (page == EJECT) {
		head = now_on.sum >= SOME ? s : head;
		text = now_on.served ? "The computer says when it is done" : text; /* a program there does the rest */
	} else if (moves) {
		sum_text(s, now_on.sum);
		if (now_on.rate) { /* it has been measured */
			append(s, ", ");
			amount(b, now_on.rate);
			tr_put(s + strlen(s), "_/s", b);
		}
		more = s;
	} else if (page == UNPLUG && now_on.sum >= SOME) {
		more = s;
	}
	ui_center(HEAD_Y, &f_bold, head, what == TORN || what == FAILS ? T->rec : T->text);
	FIT_LINES(text, more ? 2 : 3);
	y = HEAD_Y + 18 + (3 - ui_lines(0, text, -1) - !!more) * 4; /* there is room for three lines */
	if (more && !below)
		ui_center(y, &f_body, more, T->text), y += 16;
	int lines = ui_lines(y, text, below ? T->text : T->dim);
	if (below)
		ui_center(y + 16 * lines, &f_body, more, T->dim);
}

static void scene(void)
{
	static const char *const answers[] = { "Go on", "Stop anyway" };
	g_grad(T->bg, T->bg2);
	if (alarm_rings == RINGS_NOW) {
		alarm_scene();
		words();
		return;
	}
	ui_status("Copy files", T->dim);
	if (page == STAYS) {
		ui_page(34, &i_usb, "Still in use", "Eject it first, or files may get lost");
		scene_answers(answers);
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
	if (p == STAYS)
		ui_scroll = sel = glide = safe = 0; /* what changes nothing lies in the light first */
	rows = 2;
	page_t = clock_ms();
	if (p != page) { /* a copy that begins has nothing to do with how fast it went before */
		now_on.rate = 0;
		figures_t = page_t;
		counted = traffic.taken + traffic.given;
	}
	page = (uint8_t)p;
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
extern uint8_t usb_stays_part[], __usb_stays_most[]; /* link.ld */
#define LOAD load
#endif

/* What happens only when it begins and when it ends: usbdisk.h */
static uint32_t rest_of_it(void) { return LOAD("NOCCOPY0APP", strip, sizeof(strip)); }

/* What is to ring as long as the computer has the storages: as many as one looks ahead. Without a file there is only what the registers say. */
BEGINS static void look_ahead(void)
{
	uint32_t after = looked(), t;
	struct ahead *b = ahead;
	for (; b < ahead + AHEAD; b++) /* if the clock should know of one that is not in the file, it rings, too */
		*b = (struct ahead){ .at = NEVER, .vol = 24, .rest = 8 };
	if (clock_now() < 0 || (!table_now() && !(REG(CLOCK_CTL) & 2)))
		return;
	if (!table.mark)
		only(moment() + (uint32_t)alarm_wait());
	else /* another card may have come */
		agree(after);
	b = ahead;
	for (struct wake *a = table.a; a < table.a + table.n; a++) {
		struct wake each = *a;
		struct ahead one = { 0, (uint8_t)(a - table.a), a->vol, a->rise, a->rest, a->tune, a->days };
		if (a->later && table.nap > after)
			ahead[0] = one, ahead[0].at = table.nap;
		if (a->days)
			each.day = 0;
		for (t = after; (t = next_of(&each, t)) <= after + A_WEEK;) {
			*++b = one;
			b->at = next_of(a, t - 1) == t ? t : t + A_WEEK; /* the day that is left out */
		}
	}
}

/* The folder that the words name is there when the computer looks. A new player, and a new card, have none of the four, and get them all: whoever opens
 * the drive sees where everything belongs. If somebody threw some of them away, only this one comes back */
BEGINS static void make_folders(void)
{
	BEGINS_CONST static const char folder[KINDS][10] = { [MUSIC] = "1:/Music", [PHOTOS] = "1:/Photos", [VIDEOS] = "1:/Videos", [BOOKS] = "1:/Books" };
	for (int store = 0; store < STORES; store++) {
		DIR d;
		int can = can_write(store), none = can, at = PATH_ON(store);
		for (int kind = 0; kind < KINDS && none; kind++)
			none = f_opendir(&d, folder[kind] + at) == FR_NO_PATH;
		for (int kind = 0; kind < KINDS && can; kind++)
			if (none || kind == browse)
				f_mkdir(folder[kind] + at); /* it may be there */
	}
}

BEGINS static int begins(void)
{
	BEGINS_CONST static const char stays[] = "NOCCOPY1APP";
	if (!LOAD(stays, usb_stays_part, (uint32_t)__usb_stays_most))
		return 0;
	look_ahead();
	make_folders();
	stores = 0; /* nobody else touches them now, not even through a file that is still open, and settings stay in the clock's registers */
	disk_forget(OWN);
	disk_forget(CARD);
	usb_begin();
	begun = 1;
	was_in = (uint8_t)usb_powered();
	cable_t = seen_t = use_t = clock_ms();
	return 1;
}

static void begin(void)
{
	if (!rest_of_it() || !begins()) {
		app_say("Can't open: try again");
		return;
	}
	app_busy = 2;
	show(was_in ? SEARCH : PLUG);
	app_awake(); /* a computer may ask in the dark */
}

/* What has rung here, now that the file is there again. The computer may have put another one there: that one counts, and what was put off is noted in
 * it only if it has that alarm, too. If it has not, the clock's registers know it, and it comes again all the same. */
static void alarms_told(void)
{
	const struct wake off = table.a[ahead->number], missed = table.a[alarm_missed ? alarm_missed - 1 : 0];
	if (ticking.state & ALARM_CAME) /* another one rings, and nobody has answered yet: ringapp.c goes on with it */
		alarm_seen = minute_of(REG(CLOCK_ALARM));
	uint32_t is = looked();
	if (table_read()) {
		if (moved)
			renew(moved, is);
		for (struct wake *a = table.a; a < table.a + table.n; a++) {
			a->later = ahead->at != NEVER && a->at == off.at && a->days == off.days;
			if (a->later)
				table.nap = ahead->at, table.naps = 0;
		}
		if (alarm_missed)
			table.missed = last_of(&missed, is);
		agree(is);
	}
	table_save();
}

/* Something is at the other end of the cable. */
static int plugged(uint32_t now)
{
	int rests = !traffic.busy && now - traffic.t >= QUIET_MS, wrote = now - traffic.taken_t < QUIET_MS || (traffic.busy && traffic.t == traffic.taken_t);
	if (traffic.back_t)
		seen_t = now;
	if (traffic.stands && traffic.there && !traffic.failed) {
		seen_t = rest_t = now;
		return SEARCH;
	}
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
	for (int d = 0; d < DRIVES && !(in && traffic.there); d++)
		cut |= (uint8_t)(drives[d].open << d);
	if (in != was_in) {
		was_in = (uint8_t)in;
		cable_t = seen_t = now;
		if (in && page == TORN) { /* it begins once more, and so does what is counted */
			traffic.taken = traffic.given = traffic.failed = traffic.stands = 0, rested = lit = counted = 0;
			if (store_first()) /* after that the question at the cable leads here again, and more can be saved */
				app_busy = APP_OVER;
		}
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

static void tick(void)
{
	uint32_t t = clock_ms(), now, patience;
	if (page == STAYS)
		answer_tick();
	if (app_busy == APP_OVER) /* it ends in a moment, whatever happens until then; or it could not even begin */
		return;
	usb_alone(0);
	while (usb_work() && clock_ms() - t < TICK_MS)
		;
	now = clock_ms();
	app_busy = traffic.busy || now - traffic.t < 30000 ? 2 : 3; /* what a computer keeps back is written by then */
	if (alarm_tick()) {
		if (page == STAYS) /* there is no answer then */
			page = READY;
		app_draw(0, LCD_H);
		now = clock_ms(); /* the computer went on meanwhile */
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
	page = SEARCH;
	app_busy = APP_OVER;
	if (USB_SERVED || !store_first())
		begin();
	return 1;
}

static int key(int k)
{
	int back = k == KEY_BACK || k == KEY_PREV, row;
	if (k == KEY_POWER && begun) /* the computer does not have to wait while that menu is open */
		usb_alone(1);
	if ((alarm_rings && alarm_key()) || k == KEY_POWER)
		return 1;
	if (page != STAYS) {
		if (page >= UNPLUGGED)
			return !back && k != KEY_PLAY;
		if (back && traffic.there && !let_go) {
			show(STAYS);
			return 1;
		}
		return !back;
	}
	row = k == KEY_MENU ? -1 : answer_key(k); /* only VOL leads to a yes */
	if (row != 1 && row != -1) {
		page = READY;
		show(happens(clock_ms()));
	}
	return row != 1;
}

/* All that came is written, and the storages are read afresh: a computer may have changed anything. */
static void close(void)
{
	if (!begun)
		return;
	begun = 0;
	alarm_close();
	if (traffic.taken || cut)
		show(SAVES);
	usb_end();
#ifdef SIM
	sim_kept();
#endif
	if (traffic.failed)
		app_say(not_all);
	for (int d = 0; d < DRIVES; d++) { /* before anything is written there: f_claim() in fs.h */
		int s = d == OWN_DRIVE ? OWN : CARD;
		if ((cut >> d & 1 || drives[d].open) && store_mount(s) == FR_OK && load("NOCCOPY2APP", strip, sizeof(strip))) {
			f_claim(s, shared_buf, (uint8_t *)codec_mem, codec_place);
			if (!key_inject)
				key_inject = (uint32_t)keys_poll(); /* what is still down now: until the next time that may take long */
			sim_strip("NOCCOPY2APP");
		}
	}
	store_mount(OWN);
	card_start();
	if (alarm_rang && rest_of_it())
		alarms_told();
}

APP_HEAD app_usb = { APP_MAGIC, open, scene, key, tick, close, 1, 0, 0 };
