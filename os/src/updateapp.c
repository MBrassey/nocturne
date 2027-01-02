/* A new version from one file, and Settings > System > This player, Play there. See docs/dev/start.md, "Updates".
 *
 * The file lies in the main folder of a storage or in a folder there, and its name ends with .nocturne (newfile.h). The shell has this program look for one when
 * the player starts, when a card has come and when a computer has let go of the storages: nobody sees it then, and it only says whether there is something to
 * ask or to tell. Each file is asked about once: the archive bit, which every computer sets in a file that it writes, is taken away after that. In Settings it
 * can be had as long as it is there, and Files opens it wherever it is. The new version deletes the one in the main folder when it has run for a minute.
 *
 * Two places in front of the disk take turns (update.h), so the version that runs is never touched. First the whole file is read, and if anything is wrong
 * with it nothing has changed. Then it is written, with a head that means nothing, and read back; only if every bit is there does the place get its
 * real head, and all is read once more. Without power before that the player starts with the version it had, and afterwards with the new one. */
#include "files.h"
#include "fileui.h"
#define NO_SIGNS
#define NO_TIME
#include "figures.h"
#include "player.h"
#include "codec.h"
#include "update.h"
#include "newfile.h"
#include "nand.h"
#include "load.h"
#include "power.h"
#include "alarm.h"
#include "powermenu.h"
#include "settings.h"
#include "crash.h"
#include "kept.h"
#include "style.h"
#include "audio.h"
#include "guard.h"
#include "glance.h"
#include "bt.h"
#include "sd.h"

enum { ABOUT, SURE, ASKS, NO_POWER, WORKS, RESTARTS, SAYS, SEARCHES }; /* PAGES in tools/test_writer.py */
static uint8_t page, bad, settings, by_hand, goes_back, unwanted; /* settings: it was opened there. by_hand: by Files, with one file. goes_back: to the installed
                                                                   * version. unwanted: a version that did not start still has its place */
static const char *headline, *words;
static char text[TEXT_MOST + 16], label[TR_ROOM]; /* where such are put together */
static uint32_t shown_t, rev;

static uint32_t places;    /* the first sector of ours, as the driver counts them. 0: nothing can be written there, or nobody would start it */
static struct update head; /* of the file that this is about.. */
static char path[sizeof(((struct walk *)0)->path)]; /* ..and where that is */
static struct update own;  /* of the update that runs; no sectors in it: nobody knows how far that one reaches */
static uint8_t damaged;    /* a part of that cannot be read any more */

static void show(int p)
{
	page = (uint8_t)p;
	sel = glide = safe = 0;
	rows = p == ASKS || p == SURE || (p == ABOUT && places && update_from()) ? 2 : 0;
	shown_t = clock_ms();
	app_draw(0, LCD_H);
}

static void say(int how, const char *h, const char *t)
{
	bad = (uint8_t)how;
	headline = h;
	words = t;
	show(SAYS);
}

/* 1.10.2 */
static const char *number(uint32_t version)
{
	static char s[12];
	*s = 0;
	for (int i = 16; i >= 0; i -= 8) {
		num_str(s + strlen(s), version >> i & 255);
		if (i)
			append(s, ".");
	}
	return s;
}
static const char *about(const char *sentence, uint32_t version)
{
	tr_put(text, sentence, number(version));
	return text;
}

/* ---------- the places ---------- */

static uint32_t crc(uint32_t c, const void *from, uint32_t n)
{
	static const uint32_t part[16] = { 0x00000000, 0x1db71064, 0x3b6e20c8, 0x26d930ac, 0x76dc4190, 0x6b6b51f4, 0x4db26158, 0x5005713c,
		0xedb88320, 0xf00f9344, 0xd6d6a3e8, 0xcb61b38c, 0x9b64c2b0, 0x86d3d2d4, 0xa00ae278, 0xbdbdf21c };
	for (const uint8_t *p = from; n--; p++) {
		c = part[(c ^ *p) & 15] ^ c >> 4;
		c = part[(c ^ *p >> 4) & 15] ^ c >> 4;
	}
	return c;
}
static uint32_t check_of(const struct update *u) { return ~crc(~0u, u, sizeof(*u) - 4); }

/* The heads of both places mean nothing any more: that of the version that runs is the last one. Or those with this version, but never
 * the one that runs: a copy of it in the other place may be damaged. Returns whether there was one, or -1 if one still is there.
 * looks: they stay */
static int let_go(uint32_t version, int looks)
{
	uint32_t sector[128];
	struct update *u = (struct update *)sector;
	int found = 0, first = update_from() == places;
	for (int i = 0; i < UPDATE_OURS; i++) {
		uint32_t at = (uint32_t)(i ^ first) * UPDATE_STEP;
		if (version && places + at == update_from())
			continue;
		if (nand_mapped(places + at, 1, sector, 0))
			return -1;
		if (memcmp(u->magic, UPDATE_MAGIC, sizeof(u->magic)) || (version && u->version != version))
			continue;
		found = 1;
		memset(u->magic, 0, sizeof(u->magic));
		if (!looks && nand_place(at, 1, sector))
			return -1;
	}
	return found;
}

/* Where so many sectors, and a page behind them for apart(), do not touch the version that runs, counted from `places` on; -1 = nowhere, or nobody knows where that
 * one ends. The installed one lies far in front of them */
enum { PER_PAGE = 32 }; /* sectors: a page of the flash */
static int room_for(uint32_t sectors)
{
	int from = (int)(update_from() - places), end = from + (int)own.sectors, n = (int)sectors + PER_PAGE;
	if (update_from() && !own.sectors)
		return -1;
	for (int at = 0; at + n <= UPDATE_OURS * UPDATE_STEP; at += UPDATE_STEP)
		if (at >= end || at + n <= from)
			return at;
	return -1;
}

/* The head of the update that runs. What the storage fills has to lie in the main memory: the controllers do not get to the variables of a program (link.ld) */
static void own_head(void)
{
	uint32_t sector[128];
	if (!nand_mapped(update_from(), 1, sector, 0))
		memcpy(&own, sector, sizeof(own));
	if (memcmp(own.magic, UPDATE_MAGIC, sizeof(own.magic)) || own.check != check_of(&own)) {
		own.sectors = 0;
		damaged = 1;
	}
}

/* Is this the version that the loader has given up, and is all of it as it was made? */
static int whole(uint32_t from)
{
	const struct update *u = (const struct update *)(void *)codec_mem;
	if (nand_mapped(from, 1, codec_mem, 0) || u->version != BOOTED->given_up || u->sectors > UPDATE_OURS * UPDATE_STEP)
		return 0;
	uint32_t c = ~0u, sum = u->crc, all = u->sectors;
	for (uint32_t at = 1, n; at < all; at += n) {
		n = PER_PAGE - at % PER_PAGE;
		if (n > all - at)
			n = all - at;
		if (nand_mapped(from + at, n, codec_mem, 0))
			return 0;
		c = crc(c, codec_mem, n * 512);
	}
	return ~c == sum;
}

/* The boot loader has given up a newer version, as it could not read it. If the power had gone away while the storage was being written, it may have met wrong
 * pages: the tables are in order again only now that the driver has started. So if that version is whole the player restarts, and the loader looks again. It is
 * starting now, and there is nothing to be seen or heard yet (shell/startup.c). What is damaged goes: went_back(). So does what is given up in spite of that, or
 * after three starts that have failed. So this is done once, until the loader has looked and given nothing up, whatever becomes of the clock and the storage */
static void misread(void)
{
	int repaired = LAST->how == REPAIRED; /* then the next start is one of those, too: counted, and as dark as this one */
	if (!places || STARTS[STARTS_NOTE] == LOOKS_AGAIN || STARTS[0] >> STARTS_BELOW)
		return;
	for (uint32_t at = places; at < places + UPDATE_OURS * UPDATE_STEP; at += UPDATE_STEP)
		if (at != update_from() && whole(at)) { /* that one runs: the other one is a copy of it */
			STARTS[STARTS_NOTE] = LOOKS_AGAIN;
			REC->how = repaired ? REPAIRED : UPDATED;
			REC->fault[1] |= repaired ? LAST->fault[1] & IN_THE_DARK : 0;
			power_restart();
		}
}

/* ---------- the files ---------- */

enum { NOTHING, NEWER, SAME, OLDER, TORN, OTHERS, BY_CABLE, NO_ROOM };

/* What is to be said of this file. Its head goes to u */
static int judge(FIL *f, struct update *u)
{
	UINT n;
	if (f_read(f, u, sizeof(*u), &n) != FR_OK || n != sizeof(*u) || memcmp(u->magic, UPDATE_MAGIC, sizeof(u->magic)))
		return TORN;
	if (u->format != UPDATE_FORMAT) /* the rest may mean something else there */
		return BY_CABLE;
	if (u->check != check_of(u))
		return TORN;
	for (int i = 0; i < 3; i++)
		u->news[i][sizeof(u->news[i]) - 1] = 0;
	if (memcmp(u->player, UPDATE_PLAYER, sizeof(u->player)))
		return OTHERS;
	if (u->version <= VERSION_NUMBER)
		return u->version < VERSION_NUMBER ? OLDER : SAME;
	if (f_size(f) != (FSIZE_t)u->sectors * 512)
		return TORN;
	return u->sectors > UPDATE_OURS * UPDATE_STEP - PER_PAGE ? BY_CABLE : room_for(u->sectors) < 0 ? NO_ROOM : NEWER;
}

/* The player is being switched on: nobody waits to hear that there is nothing new */
static int starting(void) { return clock_ms() < 10000; }

/* This version has run for a minute: now, or the last time */
static int proven(void)
{
	return !STARTS[0] || (LAST->magic == REC_MAGIC && LAST->how != NEW_VERSION && LAST->up_ms >= 60000);
}

/* The newest file that can be had, or else one that something is to be said about: that goes to `head` and `path`, and found() says what it is. looks: only
 * those that nobody was asked about yet, where that can be noted down, and nobody who did not want a version is asked about one before it; and what is not
 * needed any more is deleted, but not from somebody's folders. A GLANCE leaves these out. search() goes on for so long, and returns whether it is at its end */
enum { LOOKS = 1, GLANCE };
static uint8_t best, round, goes_on; /* round: first the main folders of both storages, then the folders there */
static uint32_t known;
static int found(void) { return best == NEWER && head.version <= known ? NOTHING : best; }
static int search(int looks, uint32_t ms)
{
	static struct walk w;
	static struct update u;
	w.since = clock_ms();
	w.ms = ms;
	if (!round && !goes_on)
		new_waits = 0;
	for (; round < (looks == GLANCE ? 1 : 2) * STORES; round++, goes_on = 0) {
		int s = round % STORES;
		if (!HAS(s) || (looks && !can_write(s)) || (!goes_on && !walk_begin(&w, s, round >= STORES)))
			continue;
		goes_on = 1;
		while (walk_next(&w)) {
			FIL f;
			f_found(walk_dir(&w), &f);
			int is = judge(&f, &u);
			new_waits |= (uint8_t)((is == NEWER && u.version != BOOTED->given_up) << s);
			if (looks && !(w.info.fattrib & AM_ARC)) {
				if (is == SAME && proven() && !w.deep)
					f_unlink(w.path);
				else if (is == NEWER && u.version > known)
					known = u.version;
				continue;
			}
			if (is == NEWER ? best == NEWER && u.version <= head.version : best)
				continue;
			best = (uint8_t)is;
			head = u;
			strcpy(path, w.path);
		}
		if (clock_ms() - w.since >= ms)
			return 0;
	}
	return 1;
}

/* The same for longer than somebody presses a button: that is not lost */
static int search_long(int looks, uint32_t ms)
{
	void (*others)(void) = feed_also; /* the radio may just be recorded: that goes first */
	key_inject = (uint32_t)keys_poll();
	glance_begins();
	if (!others)
		feed_also = glance;
	int end = search(looks, ms);
	feed_also = others;
	glance_ends();
	return end;
}

/* The one that somebody has opened in Files */
static int this_one(void)
{
	FIL f;
	path_join(path, file_dir, file_name);
	return !places ? BY_CABLE : f_open(&f, path, FA_READ) == FR_OK ? judge(&f, &head) : TORN;
}

static void seen(void)
{
	if (can_write(store_of(path)))
		f_seen(path);
}

/* Has the loader given up another version than the one that runs? 1 = its head is still there. A damaged copy of the one that runs
 * goes without a word: this one is whole */
static int went_back(void)
{
	int others = BOOTED->given_up != own.version;
	return BOOTED->given_up && let_go(BOOTED->given_up, others) > 0 && others;
}

/* Is there something to ask, or to tell? A file of the version that runs, at a start, may be the one that it came from: when the power has gone away just
 * after that */
static int look(int looks, uint32_t ms)
{
	if (!places)
		return 0;
	if (went_back())
		return APP_UPDATE + 1;
	int end = looks == GLANCE ? search(looks, ms) : search_long(looks, ms), what = found();
	if (what == NOTHING || (looks == GLANCE && !end)) /* another look comes after this one */
		return 0;
	if ((what != SAME && what != OLDER) || !starting())
		return APP_UPDATE + 1;
	seen();
	return 0;
}

static const char with_computer[] = "To get a newer one, install it with a computer, like this one";

static void tell_about(int what)
{
	const char *h = "Nothing to do", *t;
	if (what == NOTHING || (settings && (what == SAME || what == OLDER))) {
		show(ABOUT);
		return;
	}
	if (what == NEWER) {
		show(ASKS);
		return;
	}
	seen();
	if (what == SAME || what == OLDER) {
		t = about("The player has version _ already", VERSION_NUMBER);
	} else if (what == TORN) {
		h = "Not complete";
		t = "Copy the file again. Wait until the computer is done before you unplug it";
	} else if (what == OTHERS) {
		h = "Wrong player";
		t = "This file is for a different model. Nothing was changed";
	} else {
		h = what == NO_ROOM ? "No room" : "Not this way";
		t = what == NO_ROOM ? "Go back to the first version in Settings, then update from there" : with_computer;
	}
	say(what == SAME || what == OLDER ? WELL : SO_SO, h, t);
}

/* ---------- onto the player ---------- */

enum { LIST = 15, APART = 4 }; /* sectors of the list of files behind the head; and pages: apart() */
enum { READS, WRITES, READS_BACK, ONCE_MORE, PASSES };
static uint8_t pass, picture; /* picture: 0 = not looked for yet, 1 = it is there */
static uint32_t to, at, total, card;
static FIL file;

static int powered(void) { return !battery_weak() && (battery_now > 3 || battery_now & 1); }

static uint8_t anew; /* a new start comes next, for the sake of the storage */

/* The version that runs has not been touched. If the storage has closed, the shell starts the player anew for its sake once this program has ended (store_first()), and then the file is asked
 * about once more: so nobody has seen it yet. */
static void refused(void)
{
	if (pass == ONCE_MORE && !goes_back)
		let_go(head.version, 0);
	anew = (uint8_t)store_first();
	if (battery_weak() && !nand_closed())
		show(NO_POWER);
	else
		say(SO_SO, "Not saved", anew ? "The player restarts to put its storage in order. Then it asks you again" : "The player can't store it. Nothing was changed");
}

static void unread(void)
{
	new_waits &= (uint8_t)~(1 << store_of(path)); /* whatever its head says */
	if (store_of(path) == OWN || (disk_card() == 1 && sd_id == card))
		tell_about(TORN);
	else
		say(SO_SO, "No card", "You took it out. Put it in and start again");
}

/* The chip keeps two bits in a cell. If the power goes away while a page is written, one that was written shortly before may be lost, too (docs/dev/store.md). So
 * pages that nobody needs go between what was compared and the head, and behind the head: then the next update cannot harm this one, either. */
static int apart(void)
{
	memset(codec_mem, 0, PER_PAGE * 512);
	for (int i = 0; i < APART; i++)
		if (nand_place(to + (head.sectors + PER_PAGE - 1) / PER_PAGE * PER_PAGE, PER_PAGE, codec_mem))
			return -1;
	return 0;
}

/* 1 = what was written is there to stay, whatever is written next, and the boot loader finds it at the next start: it reads by the lists of the boot program, and
 * only nand_leave() makes sure that these know of all of it */
static int stays(void)
{
	if (nand_flush())
		return 0;
	nand_leave();
	return !nand_closed();
}

/* The next page. The head has a check of its own, and it says who may start this only when everything behind it is right. */
static void work(void)
{
	uint8_t *buf = (uint8_t *)codec_mem;
	uint32_t n = head.sectors - at < PER_PAGE ? head.sectors - at : PER_PAGE, skip = at ? 0 : 512, sector[128];
	UINT got;
	int failed;
	if (pass < READS_BACK)
		failed = f_read(&file, buf, n * 512, &got) != FR_OK || got != n * 512;
	else
		failed = nand_mapped(places + to + at, n, buf, 0) != 0;
	if (!at && !failed)
		failed = pass == READS ? ~crc(~0u, buf + 512, LIST * 512) != head.list : pass == ONCE_MORE && memcmp(buf, &head, sizeof(head));
	if (failed) {
		pass < READS_BACK ? unread() : refused();
		return;
	}
	total = crc(at ? total : ~0u, buf + skip, n * 512 - skip);
	if (pass == WRITES) {
		memset(buf, 0, skip / 64);
		memset(buf + n * 512, 0, (PER_PAGE - n) * 512);
		if (nand_place(to + at, PER_PAGE, buf)) {
			refused();
			return;
		}
	}
	at += n;
	if (at < head.sectors)
		return;
	at = 0;
	if (~total != head.crc) {
		pass < READS_BACK ? unread() : refused();
		return;
	}
	if (pass == READS)
		f_lseek(&file, 0);
	if (pass == WRITES && !stays()) {
		refused();
		return;
	}
	if (pass++ == READS_BACK) {
		if (nand_system(0, 1, sector)) {
			refused();
			return;
		}
		head.installed = sector[4]; /* only this installation can start it */
		head.check = check_of(&head);
		memcpy(sector, &head, 512);
		if (apart()) {
			refused();
			return;
		}
		/* Whatever the chip refuses from here on, the new version may be complete: the boot loader finds its head without the lists of the storage. That cannot be read
		 * back once it has closed. So the loader has the last word: it reads all of it. If the head is missing, the version from before asks about the file again */
		nand_place(to, 1, sector);
		apart();
		if (!stays()) {
			pass = PASSES;
			show(RESTARTS);
		}
	} else if (pass == PASSES) {
		seen();
		show(RESTARTS);
	}
}

/* After a yes: the file's version, or back to the installed one */
static void begin(void)
{
	if (!powered()) {
		show(NO_POWER);
		return;
	}
	if (!app_alone(-1)) /* the radio is recorded. If that may end, Play is pressed here once more */
		return;
	if (goes_back) {
		show(RESTARTS);
		return;
	}
	to = (uint32_t)room_for(head.sectors);
	at = pass = picture = 0;
	card = sd_id;
	if (f_open(&file, path, FA_READ) != FR_OK)
		unread();
	else
		show(WORKS);
}

/* What comes now is for the boot loader to say. Whatever has failed before, this is something else; and what was written it reads as a whole, this time. */
static void leave(void)
{
	audio_halt();
	guard_off();
	settings_last(NEW_VERSION);
	if (goes_back) { /* An earlier version reads these bits in another way, and would ring at a wrong time. Whoever knows the alarms works the next one out anew */
		lasting(CLOCK_BITS, 0);
		rtc_keep();
	}
	bt_power(0);
	store_rests();
	uint32_t note = goes_back ? 0 : START_WHOLE;
	STARTS[0] = note;
	STARTS[1] = note ? ~note ^ STARTS_MARK : 0;
	delay(400);
	power_restart();
}

/* ---------- what is seen ---------- */

/* As the installer has it (tools/screen.py), with the middle of the startup picture above the words. That comes back to where the sound has its buffers: the song
 * has ended by then. A theme of the listener's own may have dark words, and does without it. */
enum { WORDS_Y = 82, BAR_X = 12, BAR_W = LCD_W - 2 * BAR_X, BAR_Y = 134, NOTE_Y = 143, FROM_ROW = 24, PICTURE_ROWS = 80, FADES = 16 };
static struct shown { uint8_t px[PICTURE_ROWS][LCD_W]; uint16_t colour[BOOT_COLOURS]; } *const shown = (struct shown *)(void *)shared_buf;
_Static_assert(sizeof(struct shown) <= SHARED_BUF, "size");
extern const uint16_t boot_colour[][BOOT_COLOURS]; /* style.c, AT_LIGHT */
static int picture_read(void)
{
	int t = theme_idx;
	uint32_t at = t < NTHEMES && player_start_code() ? image_file("NOCBOOT ART", 0) : 0; /* that belongs to the start */
	if (!at || !image_read((at += 8) + FROM_ROW * LCD_W, shown->px, sizeof(shown->px)))
		return 0;
	if (t < BOOT_NEAR)
		return image_read(at + LCD_H * LCD_W + (uint32_t)t * sizeof(shown->colour), shown->colour, sizeof(shown->colour));
	if (!player_light()) /* where the start's code was */
		return 0;
	memcpy(shown->colour, boot_colour[t - BOOT_NEAR], sizeof(shown->colour));
	return 1;
}

static void scene_picture(void)
{
	g_grad(0, 0);
	for (int y = g_y0; y < g_y1 && y < PICTURE_ROWS; y++) {
		uint16_t *p = g_line(y);
		int light = PICTURE_ROWS - 1 - y;
		for (int x = 0; x < LCD_W; x++) {
			uint16_t c = shown->colour[shown->px[y][x]];
			p[x] = light < FADES ? g_mix(0, c, light) : c;
		}
	}
}

static void scene_work(void)
{
	char s[8];
	uint32_t all = PASSES * head.sectors, done = pass * head.sectors + at;
	int part = (int)(done * 100 / all);
	if (picture == 1) {
		scene_picture();
	} else {
		g_grad(T->bg, T->bg2);
		big_sign(34, &i_gear);
	}
	ui_center(WORDS_Y, &f_bold, page == WORKS ? "Updating" : "Restarting", T->text);
	num_str(s, (uint32_t)part);
	g_text(&f_bold, (figures_in(s, 112, WORDS_Y + 33, 110, 0) >> 4) + 2, WORDS_Y + 20, "%", T->accent);
	g_rrect(BAR_X, BAR_Y, BAR_W, 5, 2, T->surface);
	g_rrect(BAR_X, BAR_Y, BAR_W * part / 100, 5, 2, T->accent);
	ui_center(NOTE_Y, &f_body, pass < READS_BACK && store_of(path) == CARD ? "Leave the card in" : "One moment", T->dim);
}

static void scene(void)
{
	const char *answer[2] = { "Not now", "Update now" };
	char s[TR_ROOM];
	if (page == WORKS || (page == RESTARTS && !goes_back)) {
		scene_work();
		return;
	}
	g_grad(T->bg, T->bg2);
	ui_status(page == ASKS ? "New version" : page == SURE ? "Are you sure?" : "Version", T->dim);
	append(append(strcpy(s, os_name), " "), number(page == ASKS ? head.version : VERSION_NUMBER));
	if (g_width(&f_bold, s) > LCD_W - 8) /* 10.11.12: without the name */
		strcpy(s, number(page == ASKS ? head.version : VERSION_NUMBER));
	if (page == SAYS) {
		ended(140, shown_t, bad, headline, words);
	} else if (page == SEARCHES) {
		tell(20, LCD_H, &i_gear, s, "One moment");
	} else if (page == RESTARTS) {
		tell(20, LCD_H, &i_gear, "One moment", "The player restarts");
	} else if (page == NO_POWER) {
		tell(20, 138, &i_battery, "Battery low", "Charge it a little. Then it goes on by itself");
		ui_button(3, KEY_Y, &k_back, "Not now");
	} else if (page == SURE) {
		answer[0] = "Keep it";
		answer[1] = "Go back";
		tell(20, row_y(0), &i_gear, label, "Your songs and settings stay");
	} else if (page == ABOUT) {
		if (rows) {
			answer[0] = "Keep it";
			answer[1] = label;
			tr_put(label, "Back to _", number(BOOTED->installed));
		}
		tell(20, rows ? row_y(0) : 138, &i_gear, s, damaged ? "Part of it is damaged. Go back, then copy its file again" : rows ? "The first version is still there, too" :
			places ? "To get a newer one, copy its file onto the player" : with_computer);
	} else {
		int n = 0, y = row_y(0), high, sign;
		while (n < 3 && head.news[n][0])
			n++;
		high = f_bold.height + n * f_body.height;
		sign = y - 20 - high >= 36;
		y = 20 + (y - 20 - high - (sign ? 34 : 0)) / 2;
		if (sign) {
			big_sign(y, &i_gear);
			y += 34;
		}
		ui_center(y, &f_bold, s, T->text);
		y += f_bold.height;
		for (int i = 0; i < n; i++, y += f_body.height)
			centred(y, head.news[i], T->text);
	}
	if (rows)
		scene_answers(answer);
	else if (page == SAYS || page == ABOUT)
		ui_button(-3, KEY_Y, &k_play, "OK");
}

static int open(void)
{
	int looks = app_page;
	by_hand = looks == PAGE_FILE && app_next == NEXT_APPS(APP_FILES, -1);
	if (!by_hand) /* else Files begins with it, too */
		app_page = 0;
	places = BOOTED->not_from == ~BOOTED->from && BOOTED->looked < LOOK_UNKNOWN ? nand_places() : 0;
	if (looks == PAGE_MISREAD) {
		misread();
		return 0;
	}
	if (!BOOTED->given_up && BOOTED->looked - 1 < UPDATE_PLACES) /* it has looked: no button was held */
		STARTS[STARTS_NOTE] = 0;
	if (places && update_from())
		own_head();
	if (looks >= PAGE_LOOK)
		return look(looks == PAGE_GLANCE ? GLANCE : LOOKS, looks == PAGE_GLANCE ? 4 : looks == PAGE_LOOK ? 300 : 1000);
	settings = !by_hand && app_row.back;
	rev = store_rev;
	unwanted = places && went_back();
	if (unwanted)
		say(SO_SO, "It went back", about("Version _ did not start well. Nothing is lost. Wait for the next one", BOOTED->given_up));
	else if (by_hand)
		tell_about(this_one());
	else if (!places || search_long(settings ? 0 : LOOKS, 300))
		tell_about(found());
	else /* so many files: tick() goes on */
		show(SEARCHES);
	return 1;
}

static int key(int k)
{
	if (page == WORKS || page == RESTARTS)
		return 1;
	if (!settings && !by_hand && clock_ms() - shown_t < 700) /* nobody has read this yet: it was meant for what was there before */
		return 1;
	if (!rows) {
		if (k != KEY_BACK && k != KEY_PREV && k != KEY_PLAY)
			return 1;
		if (!settings || page != SAYS)
			return (page == NO_POWER || page == SEARCHES) && k == KEY_PLAY;
		show(ABOUT);
		return 1;
	}
	if (k == KEY_NEXT || (k == KEY_MENU && !sel)) /* only Down leads to a yes, as everywhere */
		return 1;
	int row = answer_key(k), here = page;
	if (row == 1 && here == ABOUT) {
		show(SURE);
	} else if (row == 1) {
		goes_back = here == SURE;
		begin();
	}
	if (row == 1 || row == -1)
		return 1;
	if (here == ASKS) {
		seen();
		if (!settings && !by_hand)
			app_say("It waits in Settings");
	}
	if (here == SURE || (here == ASKS && settings && update_from())) {
		show(ABOUT);
		return 1;
	}
	return 0;
}

/* The boot loader looks only at what it needs itself (update.h): so all of the update that runs is read while somebody looks at this page. In small pieces, as they
 * are on the stack, in the main memory (own_head()), and a song may be decoded in between */
static void look_on(void)
{
	static uint32_t to_here, sum;
	uint8_t some[1024] __attribute__((aligned(4)));
	for (int i = 0; i < 8 && to_here < own.sectors && !damaged; i++) {
		uint32_t n = own.sectors - to_here < 2 ? 1 : 2, skip = to_here ? 0 : 512;
		int failed = nand_mapped(update_from() + to_here, n, some, 1) != 0;
		sum = crc(to_here ? sum : ~0u, some + skip, n * 512 - skip);
		to_here += n;
		if (failed || (to_here == own.sectors && ~sum != own.crc)) {
			damaged = 1;
			app_draw(20, LCD_H);
		}
	}
}

static void tick(void)
{
	static uint32_t t;
	uint32_t now = clock_ms();
	if (page == RESTARTS) {
		app_busy = 2;
		if (song_file.obj.fs || now - shown_t < 200) /* until it has ended, and this page is there to be seen */
			return;
		if (goes_back && let_go(0, 0) < 0)
			refused();
		else
			leave();
	} else if (page == WORKS) {
		app_busy = 2;
		if (song_file.obj.fs)
			return;
		if (!picture) {
			audio_halt();
			guard_off();
			picture = picture_read() ? 1 : 2;
			app_draw(0, LCD_H);
		}
		do {
			work();
			wdt_feed();
		} while (page == WORKS && clock_ms() - now < 12);
		if (page != WORKS && page != RESTARTS) {
			f_close(&file);
		} else if (now - t > 90) {
			t = now;
			app_awake();
			app_draw(WORDS_Y, LCD_H - WORDS_Y);
		}
	} else {
		app_busy = page == NO_POWER || (page == SAYS && anew && now - shown_t < 15000);
		answer_tick();
		if (page == SEARCHES && search(settings ? 0 : LOOKS, 40))
			tell_about(found());
		if (page == ABOUT && rows)
			look_on();
		if (page == NO_POWER && powered())
			begin();
		else if (page == ASKS && rev != store_rev) /* the card has gone, or there is another one */
			app_busy = APP_OVER;
		else if (page == SAYS && now - shown_t < 300)
			app_draw(20, 120);
		else if (page == SAYS && anew && !app_busy)
			app_busy = APP_OVER;
		if (unwanted) {
			unwanted = 0;
			let_go(BOOTED->given_up, 0);
		}
	}
}

static void close(void)
{
	if (page == WORKS)
		f_close(&file);
	if (ringing && page != ASKS) /* what there was to say has been said */
		ringing &= (uint8_t)~THEN_APP;
}

APP_HEAD app_update = { APP_MAGIC, open, scene, key, tick, close, 0, 0, 0 };
