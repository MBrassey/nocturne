/* Files: checks a card, and formats one. See files.h. Its two large parts are in files of their own: how much a card really holds (card_size.h), and
 * what is written to one that is formatted (card_format.h). */
#include "files.h"
#include "fileui.h"
#include "player.h"
#include "codec.h"
#include "diskio.h"
#include "sd.h"
#include "style.h"

enum { QUIET, ASKED, RUN, SHOW }; /* may the music stop? may all be deleted, by app_ask()? it works; how it ended */
static uint8_t page, formats, bad; /* bad: how it ended (fileui.h) */
static struct card card;
static const char *title, *head;
static char text[4 * TR_ROOM];
static uint32_t work_done, work_all, shown_t, rev;
static uint8_t *const table_part = (uint8_t *)codec_mem, *const buf = (uint8_t *)codec_mem + 2048; /* once the music has stopped */
enum { STEP = 32 }; /* sectors, and what buf holds of them */

static void show(int p)
{
	page = (uint8_t)p;
	ui_scroll = sel = glide = 0;
	rows = 2;
	shown_t = clock_ms();
	app_draw(0, LCD_H);
}

/* It is over. how: WELL, SO_SO, ALARM */
static void result(int how, const char *h, const char *t)
{
	title = !formats ? "Check card" : how ? "Not finished" : "Formatted";
	bad = (uint8_t)how;
	head = h;
	if (t != text)
		strcpy(text, tr(t));
	show(SHOW);
}

#include "card_size.h"
#include "card_format.h"

/* ---------- checking ---------- */

/* All over the card it is read, then written, and what was written is read again: so many pieces */
enum { PLACES = 16, READS = PLACES * 8, WRITES = PLACES * 4 };
static int piece;
static struct { uint32_t at, n; } spot[WRITES]; /* where it is written: no file is there. n = 0: there is no room */
static struct speed { uint32_t sectors, us, worst; } speed[2]; /* reading, writing */
static uint32_t retries;

/* Reads or writes, and takes the time. */
static int timed(int write, uint32_t at, uint32_t n)
{
	struct speed *s = &speed[write];
	uint32_t t = cycles();
	int ok = write ? disk_write(CARD, buf, at, n) == RES_OK : !sd_read(at, n, buf);
	t = (cycles() - t) / (CYCLES_PER_MS / 1000);
	s->us += t;
	s->sectors += n;
	s->worst = t > s->worst ? t : s->worst;
	return ok;
}

static void verdict(void)
{
	const struct speed *r = &speed[0], *w = &speed[1];
	const char *t = sd_locked || (fs && !can_write(CARD)) ? "Fast enough, but it can't be changed" : !fs ? "It can be read. Format it to use it here" :
	                !w->sectors ? "It is full, but fast enough" : "Fast enough for everything";
	if (sd_retries - retries > 4)
		result(ALARM, "Bad contact", "Take the card out and put it in again");
	else if (r->worst > 150000 || r->sectors * 500 < r->us) /* less than a megabyte in a second */
		result(SO_SO, "Slow", "Songs may take a moment to start");
	else if (w->worst > 500000 || w->sectors * 1500 < w->us)
		result(SO_SO, "Slow to write", "It copies slowly, but it is fine");
	else
		result(WELL, "The card is fine", t);
}

/* The first 64 KB that are free in each sixteenth, in four pieces. real.n: as after room() */
static int find_spot(int i)
{
	uint32_t part = sd_sectors / PLACES, from = (uint32_t)i / 4 * part;
	if (real.from < from)
		real.from = from;
	if (!room(from + part))
		return 0;
	spot[i].at = real.from;
	spot[i].n = real.n > 0 ? (uint32_t)real.n : 0;
	real.from += spot[i].n;
	return 1;
}

static int write_spot(int i)
{
	pattern(spot[i].at, spot[i].n);
	return !spot[i].n || timed(1, spot[i].at, spot[i].n);
}

static int read_spot(int i)
{
	return !spot[i].n || (disk_read(CARD, buf, spot[i].at, spot[i].n) == RES_OK && is_pattern(spot[i].at, spot[i].n));
}

/* The next piece */
static int check(void)
{
	if (real.step != KNOWN)
		return measure();
	int i = piece, writes = fs && can_write(CARD) ? WRITES : 0, ok = 1;
	if (i < READS) {
		uint32_t at = (sd_sectors - 4096) / (PLACES - 1) * (uint32_t)(i / 8) / STEP * STEP;
		ok = timed(0, at + (uint32_t)(i % 8) * STEP, STEP);
	} else if ((i -= READS) < writes) {
		if (!find_spot(i))
			return 0;
		if (!real.n) /* not yet */
			return 1;
		ok = write_spot(i);
	} else if ((i -= writes) < writes) {
		ok = read_spot(i);
	} else {
		verdict();
	}
	piece++;
	work_done++;
	return ok;
}

/* ---------- at work ---------- */

/* Something could not be read or written. */
static void failed(void)
{
	all_back();
	if (!disk_card())
		result(ALARM, "No card", formats ? "You took it out. Put it in and start again" : "You took it out");
	else if (sd_id != card.id)
		result(ALARM, "Another card", "This is not the same card. Nothing on it was changed");
	else
		result(ALARM, "Damaged", formats ? "It saves nothing. Use another card" : "Copy your files to another card and use that one");
}

static void run(void)
{
	if (song_file.obj.fs)
		app_alone(-1);
	title = formats ? "Formatting" : "Checking";
	seed = cycles() ^ clock_ms() << 12;
	today = get_fattime();
	real.ends = sd_sectors;
	if (formats)
		go_on(MARK, MARKS - 1);
	show(RUN);
}

static int work(void)
{
	if (page != RUN)
		return 0;
	if (song_file.obj.fs) /* until it has ended */
		return 1;
	uint32_t t = clock_ms();
	do {
		if (sd_id != card.id || !(formats ? format() : check()))
			failed();
		wdt_feed();
	} while (page == RUN && clock_ms() - t < 40);
	return page != RUN ? 0 : 1 + formats; /* nobody could read a card that is half formatted: an alarm waits */
}

/* ---------- its pages ---------- */

static const char *who(void) { return card.name[0] ? card.name : "SD card"; }

static void scene_asks(void)
{
	static const char *const answer[] = { "Go on", "Not now" };
	scene_answers(answer);
	tell(20, row_y(0), &i_card, who(), "The music stops");
}

static void scene_works(void)
{
	char s[TR_ROOM];
	progress((int)((uint64_t)work_done * 4096 / work_all));
	centred(94, who(), T->text);
	amount(s, card.all);
	if (formats) {
		centred(113, "Leave the card in", T->dim);
		time_left(s, shown_t, work_done, work_all); /* its size, as long as that is not known */
		centred(133, s, T->dim);
		return;
	}
	centred(110, append(append(s, " "), card.kind), T->dim);
	centred(126, real.step == MARK || real.step == FILL || piece > READS ? "Writing" : "Reading", T->dim);
	ui_button(3, KEY_Y, &k_back, "Stop");
}

static void scene_ended(void)
{
	char s[TR_ROOM], b[TR_ROOM];
	ui_button(-3, KEY_Y, &k_play, "OK");
	int shown = bad == ALARM || !speed[0].us ? 0 : 1 + (speed[1].us != 0); /* how fast it reads, and writes */
	ended(shown ? 126 - 15 * (shown - 1) : 140, shown_t, bad, head, text);
	for (int i = 0; i < shown; i++) {
		amount(b, (uint64_t)speed[i].sectors * 512 * 1000000 / speed[i].us);
		tr_put(s, "_/s", b);
		fact(127 - (shown - 1 - i) * 15, i ? "Writes" : "Reads", s, T->accent);
	}
}

static void scene(void)
{
	g_grad(T->bg, T->bg2);
	style_waves();
	ui_status(title, T->dim);
	if (page == RUN)
		scene_works();
	else if (page == SHOW)
		scene_ended();
	else
		scene_asks();
}

/* What is on the card cannot be brought back. */
static void begin(void)
{
	if (!formats) {
		run();
		return;
	}
	char b[TR_ROOM];
	amount(b, card.used);
	tr_put(text, "_ of files", b);
	page = ASKED;
	app_ask(&i_card, who(), !fs ? "Can't be read here" : !card.known ? "Parts can't be read" : card.used ? text : "Almost empty", "Delete all");
}

static int open(void)
{
	DIR d;
	if (app_page & PAGE_OVER) {
		app_page &= (uint8_t)~PAGE_OVER;
		result(SO_SO, "Stopped", "The alarm rang");
		return 1;
	}
	formats = app_page == CARD_FORMAT;
	memcpy(&card, scratch, sizeof(card));
	app_page = card.direct ? PAGE_CARD : PAGE_CARD_HERE;
	title = formats ? "Format card" : "Check card";
	fs = f_opendir(&d, "/") == FR_OK ? d.obj.fs : 0;
	retries = sd_retries;
	rev = store_rev;
	work_all = formats ? MEASURED * STEP : TWINS + READS + (fs && can_write(CARD) ? 2 * WRITES + MEASURED : 0);
	if (formats && (sd_locked || !plan()))
		result(ALARM, sd_locked ? "Locked" : "Too small", sd_locked ? "It can't be changed. Old cards do that: copy your files to another card" :
		       "This card is too small to be formatted here");
	else if (song_file.obj.fs)
		show(QUIET);
	else
		begin();
	return 1;
}

static int key(int k)
{
	if (page == RUN)
		return formats || k != KEY_BACK;
	if (page == SHOW)
		return k != KEY_BACK && k != KEY_PREV && k != KEY_PLAY;
	if (k == KEY_YES) {
		run();
		return 1;
	}
	int row = answer_key(k);
	if (!row)
		begin();
	return row <= 0 && row != -2;
}

static void tick(void)
{
	static uint32_t t;
	app_busy = (uint8_t)work();
	uint32_t now_t = clock_ms();
	if (page <= ASKED) {
		answer_tick();
		if (page == ASKED || rev != store_rev) /* the answer was no; or it was pulled out */
			app_busy = APP_OVER;
	} else if (page == RUN ? now_t - t > 90 : now_t - shown_t < 300) {
		t = now_t;
		app_draw(20, 130);
	}
}

static void close(void)
{
	all_back();
	make_way(page == RUN);
}

APP_HEAD app_card = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 0 };
