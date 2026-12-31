/* The player as two drives at a computer (usbdisk.c, with usbdev.c and clock.c), on a model of the controller, of both storages and of the
 * time each of them takes: found and used as Linux, Windows and macOS do it, at both speeds; commands that do not fit what the computer
 * expects; nonsense; resets, sleep and a pulled cable at any moment, also while something is written; storages that fail, a card that
 * is pulled out or exchanged; a controller that hangs, hears nothing or loses something. What the player has confirmed must be in the
 * storage afterwards, whatever happens then. The player and the computer run side by side, each with a clock of its own: whoever is behind
 * goes on. */
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ucontext.h>
#include "hw.h"
#include "nand.h"
#include "sd.h"
#include "usbdev.h"
#include "usbdisk.h"
#include "usbhw.h"

static int fails, step, vanishes; /* how often USB may have gone off with the cable in: only where a scene says so */
static const char *scene = "";
#define CHECK(c, m) do { if (!(c) && fails++ < 20) printf("FAIL %s:%d %s (%s %d)\n", __FILE__, __LINE__, m, scene, step), fflush(stdout); } while (0)

static void pass(double n);

/* On the player these lie in main memory, all of the program's own variables do not. */
uint8_t codec_place[20480], shared_buf[18432], more_buf[9216];
uint32_t codec_mem[4800];
extern uint8_t usb_more[16384];
static int reaches(const void *p, uint32_t n)
{
	const struct { const void *at; size_t size; } main_memory[] = { { codec_place, sizeof(codec_place) }, { codec_mem, sizeof(codec_mem) },
		{ shared_buf, sizeof(shared_buf) }, { usb_more, sizeof(usb_more) } };
	for (int i = 0; i < 4; i++)
		if ((uintptr_t)p - (uintptr_t)main_memory[i].at + n <= main_memory[i].size)
			return 1;
	return 0;
}
#include "usbchip.h"

/* ---- time: that of the player is us, of the computer wire */
static double wire;
static ucontext_t computer, player;
static int inside; /* the player runs */

#define APART 4 /* us that one may be ahead of the other: they take turns less often */
static void pass(double n)
{
	int ms = (int)(us / 1000);
	us += n;
	for (; ms < (int)(us / 1000); ms++)
		uh_frame();
	if (inside && us > wire + APART) {
		inside = 0;
		swapcontext(&player, &computer);
		inside = 1;
	}
}

static void spend(double n)
{
	for (wire += n; us < wire - APART;)
		swapcontext(&computer, &player);
	changes(); /* what the player wrote to a register last has happened, too */
}

/* ---- the storages */
#define SECTORS 16384u
#define SHIFT   24  /* the flash's first page begins so many sectors before the storage */
static uint8_t disk[2][SECTORS * 512];
uint32_t nand_sectors = SECTORS, sd_sectors, sd_id, sd_retries, sd_errors;
uint8_t nand_writes = 1, sd_locked, lcd_sends;
static int own_ok = 1, own_shut, card_in = 1, card_new, card_bad, slow, torn; /* card_new: it was exchanged; torn: 0 or one of so many writes fails */
static unsigned page_reads, page_writes, card_writes, merges;
static double own_read = 700, own_write = 2400, card_kb = 85, card_find = 300, card_busy = 1500;

static int lent;
void codec_lend(void) { lent = 1; }

static void takes(double n)
{
	for (; n > 0; n -= 100) {
		pass(n < 100 ? n : 100);
		wdt_feed();
	}
}

int nand_writable(void) { return nand_writes && own_ok && !own_shut; }
int nand_closed(void) { return own_shut; }
uint32_t nand_block(uint32_t lba) { return (lba + SHIFT + 16383) / 16384 * 16384 - SHIFT; }
int nand_flush(void) { return 0; }

int nand_read(uint32_t lba, uint32_t n, void *buf)
{
	CHECK(lba + n <= SECTORS && n && n <= 32, "a sector that is not there");
	if (own_shut)
		return -1;
	pass(own_read); /* no interrupts, nobody is fed */
	memcpy(buf, disk[0] + lba * 512, n * 512);
	page_reads++;
	wdt_feed();
	return 0;
}

int nand_write(uint32_t lba, uint32_t n, const void *buf)
{
	CHECK(lba + n <= SECTORS && n && n <= 32, "a sector that is not there");
	CHECK(nand_writes, "it may only be read");
	if (torn && !(rand() % torn))
		own_shut = 1;
	if (own_shut)
		return -1;
	uint8_t was[32 * 512];
	memcpy(was, buf, n * 512);
	pass(own_write / 2);
	wdt_feed();
	if (slow && !(rand() % slow)) { /* a block is put in order */
		merges++;
		for (int i = 0; i < 200; i++) {
			pass(5000);
			wdt_feed();
		}
	}
	pass(own_write / 2);
	CHECK(!memcmp(was, buf, n * 512), "it changes while it is written");
	memcpy(disk[0] + lba * 512, was, n * 512);
	page_writes++;
	wdt_feed();
	return 0;
}

int sd_here(void) { takes(30); return card_in && !card_new; }
int sd_init(void)
{
	takes(card_in ? 60000 : 9000);
	card_new = 0;
	sd_sectors = card_in ? SECTORS : 0;
	return !card_in;
}
static int card(uint32_t lba, uint32_t n)
{
	CHECK(lba + n <= SECTORS && n && n <= 32, "a sector that is not there");
	takes(card_find + n * 512 / 1000. * card_kb);
	return !card_in || card_new || card_bad;
}
int sd_read(uint32_t lba, uint32_t n, void *buf)
{
	if (card(lba, n))
		return 1;
	memcpy(buf, disk[1] + lba * 512, n * 512);
	return 0;
}
int sd_write(uint32_t lba, uint32_t n, const void *buf)
{
	CHECK(!sd_locked, "it is locked");
	takes(card_busy);
	if (card(lba, n))
		return 1;
	memcpy(disk[1] + lba * 512, buf, n * 512);
	card_writes++;
	return 0;
}

/* ---- the player */
int far_key;
static int recovered, leave, left;
void power_recovery(void) { recovered++; usb_wish = USB_CONTENT; }
void (*feed_also)(void);
void wdt_feed(void)
{
	if (feed_also)
		feed_also();
	usb_poll();
}

/* The sound of an alarm gets the place of a page for a while, and leaves noise there. sings: every so many looks that begins or ends; 0 = it does
 * not begin */
static int sings, sang, rings;  /* sang: how often. rings: 1 = it waits for its place, 2 = it has it */
static double longest;          /* us that it had to wait */
static void alarm(void)
{
	static double since;
	if (!rings && sings && !(rand() % sings)) {
		rings = 1;
		since = us;
	}
	if (rings == 1) {
		if (us - since > longest)
			longest = us - since;
		if (usb_lend(1)) {
			rings = 2;
			sang++;
		}
	} else if (rings == 2 && (!sings || !(rand() % sings))) {
		usb_lend(0);
		rings = 0;
	}
	if (rings == 2)
		memset(shared_buf, rand(), sizeof(shared_buf));
}

static void plays(void)
{
	inside = 1;
	usb_begin();
	changes();
	vanishes = vanished;
	for (;;) {
		if (leave) {
			int was = vanished;
			usb_end();
			leave = rings = 0;
			for (left = 1; left;) { /* something else goes on */
				pass(500);
				wdt_feed();
				speed_look();
			}
			effort.time[DECODING] += (uint32_t)rand() % (90 * CYCLES_PER_MS); /* a song that needs a high speed, until the last moment */
			usb_begin();
			changes();
			vanishes += vanished - was;
		}
		double t = us;
		usb_alone(0);
		while (usb_work() && us - t < 15000)
			;
		alarm();
		pass(300);
		wdt_feed();
		speed_look();
	}
}

/* ---- the computer: what may happen to it in the middle of something */
static uint8_t unsure[2][SECTORS];      /* 1 = of this sector nobody knows: a write of it was broken off */
static uint8_t right[2][SECTORS * 512];  /* what is confirmed */
static int cut_after = -1;               /* so many packets from now on it is all over: */
static enum { NOTHING, RESET, PULL, SLEEP, OWN_RESET } then;
static int broken;                       /* that has happened */
static int address, high_speed;

static void live(double ms) { while (ms > 0) spend(ms < 1 ? ms * 1000 : 1000), ms--; }

static void end_it(void)
{
	broken = 1;
	switch (then) {
	case RESET: uh_reset(high_speed); address = 0; break;
	case PULL: cable = 0; address = 0; break;
	case SLEEP: uh_sleep(1); live(rand() % 300); uh_sleep(0); live(rand() % 20); broken = 0; break;
	default:;
	}
}

static int curious; /* somebody else looks into the player meanwhile: at one of so many packets */
static int pauses;  /* after so many packets the computer has something else to do, and then goes on as if nothing had been */
static void look_in(void);
static void something_else(void);

static int cut(void)
{
	if (curious && !(rand() % curious))
		look_in();
	if (pauses && !--pauses)
		something_else();
	if (cut_after < 0 || cut_after--)
		return 0;
	end_it();
	return broken;
}

#include "usbpc.h"

/* ---- finding it */
static const uint8_t device[18] = { 18, 1, 0, 2, 0, 0, 0, 64, 0xd6, 0x10, 0x01, 0x11, 12, 0x3a, 1, 2, 3, 1 }; /* version 3.10.12 */
static const uint8_t config[32] = { 9, 2, 32, 0, 1, 1, 0, 0xc0, 250, 9, 4, 0, 0, 2, 8, 6, 0x50, 0, 7, 5, 0x81, 2, 0, 2, 0, 7, 5, 2, 2, 0, 2, 0 };

static void told(int kind, int language, int length, const uint8_t *is, int size)
{
	uint8_t b[600];
	int n = ask(0x80, 6, kind, language, length, b);
	size = length < size ? length : size;
	CHECK(is ? n == size && !memcmp(b, is, (size_t)size) : n == UH_STALL, "a description");
}

static void name(int which, const char *is)
{
	uint8_t b[255], s[64] = { (uint8_t)(2 + 2 * strlen(is)), 3 };
	for (size_t i = 0; i < strlen(is); i++)
		s[2 + 2 * i] = (uint8_t)is[i];
	int n = ask(0x80, 6, 0x300 | which, 0x409, 255, b);
	CHECK(n == s[0] && !memcmp(b, s, s[0]), "a name");
}

static void reset(int high)
{
	uh_reset(high);
	address = 0;
	high_speed = high;
	live(12);
}

/* Somebody is there, and stays for a tenth of a second: a computer does not trust a plug before that. */
static int appears(int ms)
{
	int there = 0;
	for (double end = wire + ms * 1000.; wire < end && there < 100; live(1))
		there = uh_plugged() ? there + 1 : 0;
	return uh_plugged();
}

static int plugged_as(int kind)
{
	uint8_t b[18] = { 0 };
	appears(2000);
	reset(1);
	return ask(0x80, 6, 0x100, 0, 18, b) == 18 && b[4] == kind;
}

enum { LINUX, WINDOWS, MAC, SYSTEMS };
static int find(int system, int high)
{
	uint8_t b[64], c[32], q[10] = { 10, 6, 0, 2, 0, 0, 0, 64, 1, 0 };
	broken = 0;
	cut_after = -1;
	cable = 1;
	CHECK(appears(9000), "it appears"); /* longer than it stays away when nothing else helps: away() in usbdisk.c */
	if (!uh_plugged())
		return 0;
	reset(high);
	told(0x100, 0, system == MAC ? 8 : 64, device, 18);
	if (system != MAC)
		reset(high);
	int to = 1 + rand() % 126;
	CHECK(ask(0, 5, to, 0, 0, 0) == 0, "its number");
	address = to;
	live(3);
	told(0x100, 0, 18, device, 18);
	memcpy(c, config, 32);
	if (!high)
		c[22] = c[29] = 64, c[23] = c[30] = 0;
	if (system == WINDOWS) {
		told(0x200, 0, 255, c, 32);
		told(0x3ee, 0, 18, 0, 0);
	} else {
		told(0x200, 0, 9, c, 32);
		told(0x200, 0, 32, c, 32);
	}
	told(0x600, 0, 10, q, 10);
	memcpy(c, config, 32);
	c[1] = 7;
	if (high)
		c[22] = c[29] = 64, c[23] = c[30] = 0;
	told(0x700, 0, 32, c, 32);
	told(0x300, 0, 255, (const uint8_t *)"\4\3\11\4", 4);
	name(1, "Nocturne");
	name(2, "Player");
	name(3, "1234ABCD00004000");
	told(0x304, 0x409, 255, 0, 0);
	told(0xf00, 0, 5, 0, 0);
	CHECK(ask(0, 9, 2, 0, 0, 0) == UH_STALL && ask(1, 11, 0, 0, 0, 0) == UH_STALL, "another configuration, and nothing in none");
	CHECK(ask(0, 9, 1, 0, 0, 0) == 0, "configured");
	CHECK(ask(0x80, 8, 0, 0, 1, b) == 1 && b[0] == 1, "and says so");
	toggle_to = toggle_from = 0;
	if (system != LINUX)
		CHECK(ask(1, 11, 0, 0, 0, 0) == 0, "its interface");
	CHECK(ask(0xa1, 0xfe, 0, 0, 1, b) == 1 && b[0] == 1, "two drives");
	CHECK(ask(0x82, 0, 0, 0x81, 2, b) == 2 && !b[0] && !b[1] && ask(0x82, 0, 0, 2, 2, b) == 2 && !b[0], "neither pipe is halted");
	return 1;
}

/* What each system wants to know first. A drive without a medium says so. */
static void first_look(int system)
{
	uint8_t b[512];
	for (int u = 0; u < 2; u++) {
		int there = u ? card_in : !own_shut, locked = u ? sd_locked : !nand_writable(), r;
		static const uint8_t inquiry[6] = { 0x12, 0, 0, 0, 36 }, five[6] = { 0x12, 0, 0, 0, 5 }, vital[6] = { 0x12, 1, 0x80, 0, 255 };
		static const uint8_t formats[10] = { 0x23, 0, 0, 0, 0, 0, 0, 0, 252 }, capacity[10] = { 0x25 };
		static const uint8_t mode[6] = { 0x1a, 0, 0x3f, 0, 192 }, mode4[6] = { 0x1a, 0, 8, 0, 4 }, mode10[10] = { 0x5a, 0, 0x3f, 0, 0, 0, 0, 0, 192 };
		static const uint8_t long_capacity[16] = { 0x9e, 0x10, [13] = 32 }, units[12] = { 0xa0, [9] = 16 };
		CHECK(command(u, inquiry, 6, 1, 36, b) == GOOD && went == 36 && b[1] == 0x80 && b[4] == 31, "who is there");
		CHECK(!memcmp(b + 8, u ? "Nocturne" "Card            " : "Nocturne" "Player          ", 24), "the drive's name");
		CHECK(command(u, five, 6, 1, 5, b) == GOOD && went == 5 && !residue, "the beginning of it");
		if (system != LINUX)
			CHECK(command(u, vital, 6, 1, 255, b) == BAD && sense == 0x524, "it has no more to say about itself");
		for (r = 0; r < 5 && simple(u, 0, 0) != GOOD && sense == 0x628; r++)
			;
		CHECK(there ? r < 2 && !sense : sense == 0x23a, "is it ready");
		if (system == WINDOWS)
			CHECK(command(u, formats, 10, 1, 252, b) == (there ? GOOD : BAD) && (!there || (went == 12 && residue == 240 && b[3] == 8 && gib(b + 4) == SECTORS * 512 / (uint32_t)block[u] && gib(b + 8) == 0x2000000u + (uint32_t)block[u])), "what sizes there are");
		if (command(u, capacity, 10, 1, 8, b) != GOOD)
			CHECK(!there && sense == 0x23a, "no size without a medium");
		else
			CHECK(there && gib(b) + 1 == SECTORS * 512 / (uint32_t)block[u] && gib(b + 4) == (uint32_t)block[u], "its size");
		if (!there)
			continue;
		CHECK(command(u, mode, 6, 1, 192, b) == GOOD && went == 4 && b[0] == 3 && b[2] == (locked ? 0x80 : 0) && !b[3] && residue == 188, "may it be written");
		CHECK(command(u, mode4, 6, 1, 4, b) == GOOD && went == 4 && !residue && b[2] == (locked ? 0x80 : 0), "the same, short");
		CHECK(command(u, mode10, 10, 1, 192, b) == GOOD && went == 8 && b[1] == 6 && b[3] == (locked ? 0x80 : 0), "the same, long");
		CHECK(command(u, long_capacity, 16, 1, 32, b) == BAD && sense == 0x520 && !went && residue == 32, "a command it does not know");
		CHECK(command(u, units, 12, 1, 16, b) == BAD && sense == 0x520, "another one");
		CHECK(simple(u, 0x1e, 1) == GOOD && drives[u].held, "it shall stay");
	}
}

/* ---- files, so to say */
static uint8_t data[2048 * 512], got[2048 * 512];

/* What the computer knows about these sectors must be what it reads. */
static void compare(int u, uint32_t at, uint32_t n, const uint8_t *b)
{
	for (uint32_t i = 0; i < n; i++) {
		uint8_t *is = right[u] + (at + i) * 512;
		if (unsure[u][at + i])
			memcpy(is, b + i * 512, 512);
		else if (memcmp(is, b + i * 512, 512)) {
			CHECK(0, "something else is read than was written");
			memcpy(is, b + i * 512, 512);
		}
		unsure[u][at + i] = 0;
	}
}

static int put(int u, uint32_t at, uint32_t n) /* sectors of 512 */
{
	uint32_t per = (uint32_t)block[u] / 512;
	for (uint32_t i = 0; i < n * 128; i++)
		((uint32_t *)(void *)data)[i] = (uint32_t)rand();
	if (!u && !at) /* what a file system says about itself */
		memcpy(data, right[0], 512);
	int r = move(u, 1, at / per, n / per, data);
	if (r == GOOD) {
		memcpy(right[u] + at * 512, data, n * 512);
		memset(unsure[u] + at, 0, n);
	} else {
		memset(unsure[u] + at, 1, n);
	}
	return r;
}

static int get(int u, uint32_t at, uint32_t n)
{
	uint32_t per = (uint32_t)block[u] / 512;
	int r = move(u, 0, at / per, n / per, got);
	if (r == GOOD) {
		CHECK(went == (int)(n * 512) && !residue, "all of it");
		compare(u, at, n, got);
	}
	return r;
}

static int whole_life(int system, int high)
{
	if (!find(system, high))
		return 0;
	first_look(system);
	return 1;
}

/* The storages hold what the computer believes. */
static void settled(void)
{
	for (int u = 0; u < 2; u++)
		if (u ? card_in && !card_bad : 1)
			compare(u, 0, SECTORS, disk[u]);
}

/* As long as something is still to be written, the player says so. */
static void rests(void)
{
	live(60);
	for (int i = 0; i < 20000 && traffic.busy; i++)
		live(1);
	live(100);
	CHECK(!traffic.busy, "it comes to an end");
	settled();
}

/* It does not go on: reset the drive, then the port, as a system does it. */
static void again(int system)
{
	broken = 0;
	cut_after = -1;
	if (!cable)
		rests();
	if (address && uh_plugged() && own_reset() >= 0 && simple(0, 0, 0) != DEAD)
		return;
	whole_life(system, rand() % 8 ? high_speed : !high_speed);
}

/* What copying looks like: long pieces one after the other, short ones in between, both drives at once. */
static void work(int times, int system)
{
	uint32_t at[2] = { 0 };
	while (times--) {
		int u = rand() % 2, r;
		uint32_t n = rand() % 3 ? 240 : 2u * (1 + (uint32_t)rand() % 128), from = at[u];
		if (rand() % 4 == 0)
			n = 2u * (1 + (uint32_t)rand() % 8);
		if (rand() % 3 == 0 || from + n > SECTORS)
			from = 2u * ((uint32_t)rand() % ((SECTORS - n) / 2 + 1));
		at[u] = from + n;
		if (rand() % 40 == 0) {
			from = rand() % 2 ? 0 : SECTORS - n; /* its ends */
			at[u] = 0;
		}
		step = times;
		r = rand() % 5 < 3 ? put(u, from, n) : get(u, from, n);
		if (r != GOOD) {
			if (!broken && !sense) printf("r=%d u=%d from=%u n=%u went=%d residue=%u\n", r, u, from, n, went, residue);
			CHECK(broken || sense, "it does not work");
			again(system);
		}
		if (rand() % 25 == 0)
			live(rand() % 200);
		if (rand() % 60 == 0)
			CHECK(simple(u, 0x35, 0) == GOOD || broken, "everything is to be in the storage");
		if (broken)
			again(system);
	}
}

/* ---- commands that do not do what the computer expects: the thirteen cases of the standard, and what follows each */
static void cases(void)
{
	static const uint8_t ready[6] = { 0 }, read8[10] = { 0x28, 0, 0, 0, 0, 8, 0, 0, 8 }, write8[10] = { 0x2a, 0, 0, 0, 0, 8, 0, 0, 8 },
		inquiry[6] = { 0x12, 0, 0, 0, 36 };
	static const struct { const uint8_t *c; int in; uint32_t len; int answer, went; uint32_t rest; const char *what; } list[] = {
		{ ready, 0, 0, GOOD, 0, 0, "1 nothing, nothing" },
		{ read8, 1, 0, DISAGREE, 0, 0, "2 it would send" },
		{ write8, 0, 0, DISAGREE, 0, 0, "3 it would take" },
		{ ready, 1, 512, GOOD, 0, 512, "4 nothing comes" },
		{ inquiry, 1, 512, GOOD, 36, 476, "5 less comes" },
		{ read8, 1, 16 * 512, GOOD, 8 * 512, 8 * 512, "5 less comes, in whole packets" },
		{ read8, 1, 8 * 512, GOOD, 8 * 512, 0, "6 what is expected" },
		{ read8, 1, 4 * 512, DISAGREE, 4 * 512, 0, "7 more would come" },
		{ write8, 1, 8 * 512, DISAGREE, 0, 8 * 512, "8 it waits as well" },
		{ ready, 0, 5 * 512, GOOD, 5 * 512, 5 * 512, "9 nobody wants that" },
		{ read8, 0, 8 * 512, DISAGREE, 8 * 512, 8 * 512, "10 both send" },
		{ write8, 0, 12 * 512, GOOD, 12 * 512, 4 * 512, "11 too much" },
		{ write8, 0, 8 * 512, GOOD, 8 * 512, 0, "12 what is expected" },
		{ write8, 0, 4 * 512, DISAGREE, 4 * 512, 0, "13 it would take more" },
		{ inquiry, 0, 512, DISAGREE, 512, 512, "both send, a little" },
		{ read8, 1, 100, DISAGREE, 0, 100, "less than a sector" },
		{ write8, 0, 700, DISAGREE, 700, 188, "a part of a sector" },
	};
	memcpy(data, right[1] + 8 * 512, 12 * 512);
	for (unsigned i = 0; i < sizeof(list) / sizeof(list[0]); i++) {
		int r = raw(1, list[i].c, list[i].c[0] & 0x20 ? 10 : 6, list[i].in, list[i].len, list[i].in ? got : data);
		step = (int)i;
		CHECK(r == list[i].answer, list[i].what);
		CHECK(went == list[i].went && residue == list[i].rest, list[i].what);
		CHECK(simple(1, 0, 0) == GOOD, "and the next one is heard");
	}
	uint8_t beyond[10] = { 0x28 };
	big(beyond + 2, SECTORS - 4);
	beyond[8] = 8;
	CHECK(command(1, beyond, 10, 1, 4096, got) == BAD && sense == 0x521 && !went, "behind the end");
	big(beyond + 2, 0xfffffffc);
	CHECK(command(1, beyond, 10, 1, 4096, got) == BAD && sense == 0x521, "far behind the end");
	beyond[0] = 0x2a;
	CHECK(command(1, beyond, 10, 0, 4096, data) == BAD && sense == 0x521 && residue == 4096, "written behind the end");
	live(300);
	settled();
}

/* ---- things that happen */
static void interrupted(int times)
{
	while (times--) {
		then = (int[]){ RESET, PULL, SLEEP }[rand() % 3];
		cut_after = rand() % (rand() % 2 ? 100 : 2000);
		slow = rand() % 4 ? 0 : 9;
		work(1 + rand() % 12, rand() % SYSTEMS);
	}
	then = NOTHING;
	cut_after = -1;
	slow = 0;
	work(5, LINUX);
	rests();
}

/* Is it known that something was cut off, until the computer goes on? The player may see a reset first, or that the cable is out. */
static void cut_off(void)
{
	for (int i = 0; i < 12; i++) {
		int writes = i & 1;
		whole_life(LINUX, 1);
		CHECK(!traffic.torn, "a new life");
		step = i;
		then = i / 2 % 3 == 0 ? PULL : i / 2 % 3 == 1 ? RESET : OWN_RESET;
		cut_after = 100;
		CHECK((writes ? put(1, 0, 240) : get(1, 0, 240)) != GOOD, "it is cut off");
		if (then != PULL)
			live(rand() % 40);
		if (then == OWN_RESET)
			CHECK(ask(0x21, 0xff, 0, 0, 0, 0) >= 0 && traffic.torn == writes, "a reset of the drive");
		if (i >= 6 && then != PULL) {
			again(LINUX);
			CHECK(!traffic.torn, "the computer goes on");
			writes = 0;
		}
		cable = 0;
		live(400);
		CHECK(!traffic.there && traffic.torn == writes, "the player knows it");
	}
	then = NOTHING;
	whole_life(LINUX, 1);
	rests();
}

/* A program on the computer reads the player's memory while files are copied, or while nothing goes on, and gives up on it. Its next request may
 * lie there before any of the player's steps: neither that nor the files may suffer. */
static int soon, has_come, answers, parts; /* soon: before which one. parts: it gives up after so many, less one */
static double at_most = 20;                /* ms: it may take the player so long to answer a request */
static int behind;                         /* and so many steps after that request comes a command: is the drive ready? */
static void meanwhile(void)
{
	static const uint8_t who[8] = { 0x80, 6, 0, 1, 0, 0, 18, 0 };
	if (soon && !--soon) {
		has_come = uh_setup(address, who) != UH_NONE;
	} else if (behind && has_come && !--behind) {
		uint8_t b[31] = "USBC";
		memcpy(b + 4, &tag, 4);
		b[14] = 6;
		CHECK(uh_out(address, 2, &toggle_to, b, 31) >= 0, "it waits for a command");
	}
}

/* One step of that, between two packets of whatever else the computer does */
static void look_in(void)
{
	static const uint8_t memory[8] = { 0xc0, 0x52, 0, 0, 0x12, 0, 0, 2 };
	static double since;
	uint8_t b[64] = { 0 };
	int one = 1, r;
	if (soon)
		return;
	if (has_come) {
		r = has_come == 1 ? uh_in(address, 0, &one, b) : uh_out(address, 0, &one, b, 0);
		if (r != UH_NAK) {
			CHECK(has_come == 1 ? r == 18 && !memcmp(b, device, 18) : !r, "an answer to something else");
			answers += has_come == 2;
			has_come = has_come == 1 ? 2 : 0;
		}
	} else if (!parts) {
		CHECK(uh_setup(address, memory) != UH_NONE, "it has gone");
		parts = 1 + rand() % 9;
		r = 0;
	} else if (parts > 1) {
		r = uh_in(address, 0, &one, b);
		CHECK(r == UH_NAK || r == 64, "a part of its memory");
		parts -= r != UH_NAK;
	} else {
		parts = r = 0;
		soon = 1 + rand() % 60;
	}
	CHECK(r != UH_NAK || wire - since < at_most * 1000, "it takes too long"); /* what is under way ends first, but nothing new begins */
	if (r != UH_NAK)
		since = wire;
}

/* In the player's record: how often the DMA had to be freed, how often the computer was told to begin again */
static uint32_t noted(int i) { return ((const uint32_t *)(const void *)(codec_place + 16384))[2 + i]; }

static void looked_into(int times)
{
	unsigned cuts = uh_cut, idle;
	int system = high_speed;
	uint32_t refused = noted(1);
	uh_meanwhile = meanwhile;
	reset(high_speed); /* first by a computer that has not found out yet what it is */
	parts = answers = 0;
	while (answers < 3 * times) {
		look_in();
		spend(5);
	}
	CHECK(!high_speed || uh_cut - cuts > (unsigned)times / 10, "in the worst moment");
	uh_meanwhile = 0;
	soon = has_come = 0;
	whole_life(LINUX, system);
	uh_meanwhile = meanwhile;
	cuts = uh_cut;
	curious = 2;
	parts = answers = 0;
	for (int i = 0; i < 100 * times; i++) {
		if (rand() & 1)
			live(rand() % 3);
		CHECK(simple(rand() & 1, 0, 0) == GOOD, "it hears the next command");
		for (behind = 1 + rand() % 40; behind; spend(2))
			look_in();
		CHECK(status(0) == GOOD, "and one that comes just then");
	}
	idle = uh_cut - cuts;
	work(times, LINUX);
	while (soon || has_come) {
		look_in();
		live(1);
	}
	curious = 0;
	uh_meanwhile = 0;
	CHECK(answers > 11 * times, "it was asked often");
	CHECK(!high_speed || (idle > (unsigned)times / 4 && uh_cut - cuts - idle > (unsigned)times / 4), "and in the worst moment, too");
	CHECK(vanished == vanishes, "USB went off and on");
	CHECK(noted(1) == refused, "neither the drives nor what flows notice anything");
	rests();
}

/* The same in the middle of a transfer that the computer takes no notice of for a while. What is under way may get lost then: all is right in the
 * end, or the computer is told that it has to begin again. */
static int stands; /* ms: it lasts very long, and an alarm falls due just then */
static void something_else(void)
{
	int n = answers;
	if (stands) {
		sings = 1;
		live(stands);
		sings = 0;
		return;
	}
	live(rand() % 100);
	uh_meanwhile = meanwhile;
	do {
		look_in();
		spend(5);
	} while (answers == n);
	uh_meanwhile = 0;
}

static void paused(int times)
{
	uint32_t refused = noted(1);
	int again_ = 0;
	at_most = 60;
	parts = soon = has_come = 0;
	for (int i = 0; i < times; i++) {
		int u = rand() & 1;
		uint32_t at = 2 * ((uint32_t)rand() % 8000);
		step = i;
		pauses = 2 + rand() % 200;
		if ((rand() & 1 ? put(u, at, 200) : get(u, at, 200)) != GOOD) {
			again_++;
			again(LINUX);
		}
	}
	pauses = 0;
	at_most = 20;
	CHECK(again_ && again_ < times / 4 && again_ == (int)(noted(1) - refused), "told only if something may be lost");
	CHECK(vanished == vanishes, "USB went off and on");
	rests();
}

/* An alarm waits until nothing is on its way to the place that it needs, or from there. If the computer does not go on with that for five seconds, it
 * has to begin again. */
static void stands_still(void)
{
	int again_ = 0;
	for (int i = 0; i < 40; i++) {
		int u = i & 1, was = sang, r;
		uint32_t at = 2 * ((uint32_t)rand() % 8000), n = 2 * (1 + (uint32_t)rand() % (i & 4 ? 100 : 8)), refused = noted(1);
		step = i;
		stands = 5200 + rand() % 3000;
		longest = 0;
		pauses = 1 + rand() % 12;
		r = i & 2 ? put(u, at, n) : get(u, at, n);
		CHECK(sang > was || pauses, "it rings");
		CHECK(noted(1) == refused ? longest < 1e5 : longest > 4.9e6 && longest < 5.1e6, "in time");
		CHECK((r == GOOD) == (noted(1) == refused), "told only if something may be lost");
		if (r != GOOD) {
			again_++;
			again(LINUX);
		}
		stands = pauses = 0;
	}
	CHECK(again_ > 5 && again_ < 35, "both happens");
	rests();
}

/* A command is there, says the controller, but nothing of it has got into memory. The one before it must not be carried out again. */
static void swallowed(void)
{
	for (int i = 0; i < 40; i++) {
		int u = i & 1;
		uint32_t at = 2 * ((uint32_t)rand() % 8000), refused = noted(1);
		step = i;
		CHECK((i & 2 ? put(u, at, 8) : get(u, at, 8)) == GOOD, "the one before");
		uh_swallow = 1;
		CHECK((i & 4 ? put(u, 8 + at, 8) : get(u, 8 + at, 8)) == DEAD && noted(1) == refused + 1, "the computer is told");
		CHECK(own_reset() >= 0 && get(u, at, 16) == GOOD, "and says it once more");
	}
	rests();
}

/* The controller fails: a transfer cannot be stopped, no request comes through, or its DMA hangs. Then only a new start helps, and the
 * computer has to notice that the player was away. If it waits for an answer, that takes it five seconds. */
static double away_for(double ms) /* how long, or 0: it does not go away within that time */
{
	double end = wire + ms * 1000, t;
	while (wire < end && uh_plugged())
		live(1);
	if (uh_plugged())
		return 0;
	for (t = wire, end = wire + 2e7; wire < end && !uh_plugged();)
		live(1);
	address = 0;
	CHECK(vanished == ++vanishes, "it goes away once");
	return (wire - t) / 1000;
}

static void begins_to_read(void)
{
	uint8_t b[31] = "USBC";
	b[9] = 0x80;
	b[12] = 0x80;
	b[14] = 10;
	b[15] = 0x28;
	b[23] = 32;
	bulk_out(b, 31);
	live(3);
}

static void broken_controller(void)
{
	double t;
	uh_quirks = UH_HOLDS;
	for (int i = 0; i < 6; i++) {
		step = i;
		whole_life(LINUX, 1);
		begins_to_read();
		if (i & 1)
			ask(0x21, 0xff, 0, 0, 0, 0);
		else
			uh_reset(1);
		t = away_for(50);
		CHECK(i & 1 ? t > 5000 && t < 7000 : t > 20 && t < 100, "a transfer that cannot be stopped");
	}
	uh_quirks = 0;
	for (int i = 0; i < 3; i++) {
		step = i;
		whole_life(LINUX, 1);
		if (i)
			begins_to_read();
		uh_hung = 1;
		if (i == 2)
			reset(1);
		CHECK(ask(0x80, 6, 0x100, 0, 18, 0) < 0, "no answer");
		t = away_for(50);
		CHECK(t > 5000 && t < 7000, "a request that does not come through");
	}
	whole_life(LINUX, 1);
	reset(1);
	for (int i = 0; i < 6; i++) {
		step = i;
		uh_deaf = 1;
		t = away_for(5000);
		CHECK(i < 3 ? t > 5000 && t < 7000 : !t, "a computer that is not heard: it tries three times");
		if (i < 3)
			live(200);
		reset(1);
	}
	uh_deaf = 0;
	CHECK(ask(0x80, 6, 0x100, 0, 18, 0) == 18, "now it is");
	reset(1);
	uh_sleep(1);
	CHECK(!away_for(5000), "a computer that sleeps");
	uh_sleep(0);
	whole_life(LINUX, 1);
	CHECK(!away_for(5000), "one that has nothing to say");
	work(10, LINUX);
	rests();
}

/* Somebody at the player ends it while the computer is at work. */
static void ended(int times)
{
	while (times--) {
		work(1 + rand() % 5, LINUX);
		uint32_t at = 2u * ((uint32_t)rand() % 8000);
		if (rand() % 2)
			put(rand() % 2, at, 200);
		leave = 1;
		for (int i = 0; i < 20000 && !left; i++)
			live(1);
		CHECK(left && !usb_drive && !feed_also, "it ends");
		settled();
		CHECK(plugged_as(0xff), "and the player is there without its drives");
		left = 0;
		address = 0;
		live(100);
		whole_life(rand() % SYSTEMS, 1);
	}
}

/* The player ends it, and begins again. */
static void restart(void)
{
	leave = 1;
	for (int i = 0; i < 20000 && !left; i++)
		live(1);
	CHECK(left && !usb_drive && !feed_also, "it ends");
	left = address = 0;
	live(100);
}

/* An error may come late, but then it has to stay: after a write error Linux repeats the command, whatever that was, and every two seconds it asks
 * whether the drive is ready. An error that is told once would never reach the program that writes. Returns what is said to a write. */
static int complains(int unit)
{
	int r = GOOD, said;
	for (int i = 0; i < 5 && r == GOOD; i++)
		r = put(unit, 640u * (uint32_t)i, 64);
	said = r == BAD ? (int)sense : 0;
	for (int i = 0; i < 7; i++) {
		CHECK(simple(unit, 0, 0) == GOOD, "it is ready all the same");
		CHECK(put(unit, 640, 64) == BAD && (int)sense == said, "nothing more is taken");
		CHECK(simple(unit, 0x35, 0) == BAD && sense == 0x30c, "not everything is in the storage");
	}
	return said;
}

/* It is ejected, and taken in again. */
static void anew(int unit)
{
	CHECK(simple(unit, 0x1b, 2) == GOOD && simple(unit, 0x1b, 3) == GOOD && simple(unit, 0x35, 0) == GOOD, "a new beginning");
	memcpy(right[unit], disk[unit], sizeof(disk[unit]));
	memset(unsure[unit], 0, sizeof(unsure[unit]));
}

static void failing(void)
{
	whole_life(LINUX, 1);
	sure = 1;
	for (int i = 0; i < 20; i++) {
		int u = i & 1;
		uint32_t at = 2 * ((uint32_t)rand() % 8000), n = 2 * (1 + (uint32_t)rand() % 60);
		CHECK(put(u, at, n) == GOOD && !memcmp(disk[u] + at * 512, right[u] + at * 512, n * 512), "it is in the storage already");
	}
	card_bad = 1;
	CHECK(put(1, 640, 64) == BAD && sense == 0x30c, "and its answer is the right one");
	card_bad = sure = 0;
	live(1600);
	anew(1);
	CHECK(put(1, 640, 64) == GOOD, "and it takes something again");

	put(0, 100, 20);
	own_shut = 1;
	CHECK(complains(0) == 0x727, "the computer hears that nothing is saved any more"); /* it can only be read from now on */
	CHECK(get(0, 9000, 8) == BAD && sense == 0x311, "nor read");
	CHECK(get(1, 5000, 8) == GOOD, "the card goes on");
	live(200);
	own_shut = own_ok = 0;
	anew(0);
	CHECK(put(0, 640, 64) == BAD && sense == 0x727, "until the player has put it in order");
	memset(unsure[0], 0, sizeof(unsure[0]));
	own_ok = 1;
	restart();
	whole_life(LINUX, 1);
	CHECK(put(0, 640, 64) == GOOD, "then it is written again");

	put(1, 100, 20);
	card_bad = 1;
	CHECK(complains(1) == 0x30c, "nor on the card");
	CHECK(get(1, 9000, 8) == BAD && sense == 0x311, "nor read there");
	card_bad = 0;
	live(200);
	if (rand() & 1) {
		anew(1);
	} else { /* or the cable comes out, and in again */
		cable = 0;
		live(300);
		whole_life(LINUX, 1);
		CHECK(simple(1, 0x35, 0) == GOOD, "a new beginning");
		memcpy(right[1], disk[1], sizeof(disk[1]));
		memset(unsure[1], 0, sizeof(unsure[1]));
	}
	CHECK(put(1, 640, 64) == GOOD, "and the card takes something again");
	work(20, LINUX);

	for (int i = 0; i < 6; i++) { /* it is pulled out while the computer writes, and another one comes in */
		int r;
		put(1, 7 + 100 * (uint32_t)i, 40);
		if (i & 1)
			live(200);
		card_in = 0;
		if (i & 2)
			live(2000);
		for (r = 0; r < 9 && (simple(1, 0, 0) == GOOD || sense == 0x30c); r++)
			live(200);
		CHECK(simple(1, 0, 0) == BAD && sense == 0x23a, "no card");
		CHECK(get(1, 100, 8) == BAD && sense == 0x23a, "nothing to read");
		CHECK(put(1, 100, 8) == BAD && sense == 0x23a, "nor to write to");
		CHECK(get(0, 100, 8) == GOOD, "the other drive goes on");
		for (uint32_t k = 0; k < sizeof(disk[1]); k += 997)
			disk[1][k] ^= (uint8_t)rand();
		memcpy(right[1], disk[1], sizeof(disk[1]));
		memset(unsure[1], 0, sizeof(unsure[1]));
		card_in = 1;
		for (r = 0; r < 4 && simple(1, 0, 0) == BAD && sense == 0x23a; r++)
			live(700);
		CHECK(sense == 0x628, "another card");
		CHECK(simple(1, 0, 0) == GOOD && get(1, 100, 8) == GOOD, "it can be used");
		work(5, LINUX);
	}
	rests();
}

static void locked(void)
{
	nand_writes = 0;
	sd_locked = 1;
	restart();
	for (int system = 0; system < SYSTEMS; system++) {
		whole_life(system, 1);
		for (int u = 0; u < 2; u++) {
			CHECK(put(u, 2, 240) == BAD && sense == 0x727 && residue == 240 * 512, "nothing is written");
			memset(unsure, 0, sizeof(unsure));
			CHECK(get(u, 0, 240) == GOOD, "but read");
		}
	}
	rests();
	nand_writes = 1;
	sd_locked = 0;
	restart();
	whole_life(LINUX, 1);
}

static void ejected(void)
{
	whole_life(WINDOWS, 1);
	for (int u = 0; u < 2; u++) {
		put(u, 300, 10);
		CHECK(simple(u, 0x1e, 0) == GOOD && !drives[u].held, "it may go");
		CHECK(simple(u, 0x1b, 2) == GOOD && drives[u].out, "and goes");
		settled();
		CHECK(simple(u, 0, 0) == BAD && sense == 0x23a, "nothing there");
		CHECK(get(u, 0, 8) == BAD && sense == 0x23a, "nothing to read");
	}
	CHECK(simple(0, 0x1b, 3) == GOOD && simple(0, 0, 0) == GOOD && get(0, 300, 10) == GOOD, "it is taken in again");
	reset(1);
	address = 0;
	CHECK(drives[CARD_DRIVE].out, "a reset does not bring it back");
	cable = 0;
	live(100);
	whole_life(MAC, 1); /* another computer gets both */
}

/* A computer that gives one command after the other and never fetches an answer. No more of that is taken in than there is room for, and whoever uses
 * the drives afterwards reads what belongs there. */
static void careless(int times)
{
	while (times--) {
		int k = 0;
		step = times;
		for (patience = 2e4; k < 20; k++) { /* some with data, most without */
			uint32_t w[8] = { 0x43425355, ++tag, k % 5 ? 0 : 8 * 512 };
			uint8_t *b = (uint8_t *)w;
			b[12] = 0x80;
			b[13] = (uint8_t)(rand() & 1);
			b[14] = 10;
			b[15] = k % 5 ? 0 : 0x28;
			big(b + 17, k % 5 ? 0 : (uint32_t)rand() % 8000);
			b[23] = (uint8_t)(k % 5 ? 0 : 8 * 512 / block[b[13]]);
			if (bulk_out(b, 31) < 0)
				break;
		}
		patience = 3e6;
		CHECK(k < 4, "it takes in more than there is room for");
		CHECK(own_reset() >= 0, "the drives' reset");
		for (uint32_t at = 0; at < 2400; at += 240)
			CHECK(get(times & 1, at, 240) == GOOD, "all is well again");
	}
}

/* ---- anything */
static void nonsense(int times)
{
	uint8_t b[600];
	while (times--) {
		step = times;
		if (!address || !uh_plugged())
			whole_life(rand() % SYSTEMS, rand() % 2);
		int kind = rand() % 7, n;
		if (kind == 0) { /* no command at all */
			n = rand() % 513;
			for (int i = 0; i < n; i++)
				b[i] = (uint8_t)rand();
			bulk_out(b, (uint32_t)n);
			patience = 2e4;
			bulk_in(b, 512);
		} else if (kind == 1) { /* nearly one */
			uint32_t w[8] = { 0x43425355, ++tag, rand() % 2 ? 512u * ((uint32_t)rand() % 20) : (uint32_t)rand() << 1, 0 };
			memcpy(b, w, 32);
			b[12] = (uint8_t)rand();
			b[13] = (uint8_t)(rand() % 3);
			b[14] = (uint8_t)(rand() % 20);
			for (int i = 15; i < 31; i++)
				b[i] = (uint8_t)rand();
			b[15] = rand() % 2 ? (uint8_t)rand() : (uint8_t[]){ 0x28, 0x2a, 0x12, 3, 0x1a, 0x5a, 0x25, 0x23, 0xa8, 0xaa, 0x1b, 0x1e, 0x35, 0x2f }[rand() % 14];
			if (b[15] == 0x2a || b[15] == 0xaa) /* what it writes would not be known afterwards */
				b[17] = 0xff;
			if (b[15] == 0x1b)
				b[19] = 1;
			bulk_out(b, rand() % 9 ? 31 : rand() % 33);
			patience = 2e4;
			if (rand() % 2)
				bulk_in(got, 512u * (1 + (uint32_t)rand() % 30));
			else
				bulk_out(data, (uint32_t)rand() % 5000);
		} else if (kind == 2) { /* any request */
			patience = 2e4;
			int type = rand() & 255, number = rand() & 255, value = rand() & 0xffff;
			if (type == 0 && number == 5)
				number = 9;
			ask(type, number, value, rand() & 0xffff, rand() % 2 ? 0 : rand() % 600, 0);
		} else if (kind == 3) { /* the command, and then something else than its data */
			uint8_t c[10] = { 0x28 };
			big(c + 2, (uint32_t)rand() % 8000);
			c[8] = (uint8_t)rand();
			patience = 2e4;
			memcpy(b, "USBC", 4);
			memset(b + 4, 0, 27);
			b[9] = (uint8_t)rand();
			b[12] = 0x80;
			b[14] = 10;
			memcpy(b + 15, c, 10);
			bulk_out(b, 31);
			bulk_out(b, 31);
		} else if (kind == 4) {
			ask(2, 3, 0, rand() % 2 ? 0x81 : 2, 0, 0);
		} else if (kind == 5) {
			uint8_t c[10] = { 0x2a, 0, 0xff, 0, 0, 0, 0, 0, 4 };
			patience = 2e4;
			command(rand() % 2, c, 10, 0, 1 + (uint32_t)rand() % 9000, data);
		} else {
			uh_reset(rand() % 2);
			address = 0;
		}
		patience = 3e6;
		CHECK(!usb_wish && !far_key && !recovered, "something has happened by accident");
		if (address)
			again(rand() % SYSTEMS);
	}
	if (!address)
		whole_life(LINUX, 1);
}

/* ---- the time of the storage is all it takes */
static double speed(int u, int write, uint32_t n)
{
	uint32_t at = 0;
	double t;
	int r = GOOD;
	live(300);
	t = wire;
	for (; at < SECTORS && r == GOOD; at += n) {
		n = n < SECTORS - at ? n : SECTORS - at;
		r = write ? put(u, at, n) : get(u, at, n);
	}
	if (write)
		CHECK(simple(u, 0x35, 0) == GOOD, "and is there");
	CHECK(r == GOOD, "all of it");
	return SECTORS * 512 / (wire - t);
}

int main(int argc, char **argv)
{
	static char stack[1 << 20];
	static int times;
	times = argc > 1 ? atoi(argv[1]) : 1;
	srand(argc > 2 ? (unsigned)atoi(argv[2]) : 1);
	for (int u = 0; u < 2; u++)
		for (uint32_t i = 0; i < sizeof(disk[u]); i++)
			disk[u][i] = (uint8_t)rand();
	disk[0][11] = 0;
	disk[0][12] = 4;
	memcpy(disk[0] + 67, "\xcd\xab\x34\x12", 4);
	memcpy(right, disk, sizeof(disk));
	for (int i = 0; i < 4; i++)
		for (uint32_t k = 0; k < room[i].size; k++)
			memory[i][k] = (uint8_t)rand();
	clock_start();
	cpu_speed(MHZ_96);
	speed_start();
	cable = 1;
	getcontext(&player);
	player.uc_stack.ss_sp = stack;
	player.uc_stack.ss_size = sizeof(stack);
	makecontext(&player, plays, 0);

	scene = "found";
	for (int i = 0; i < 6; i++)
		whole_life(i % SYSTEMS, i < 3);
	CHECK(lent, "the decoder's place is taken with a word");
	scene = "cases";
	for (int high = 1; high >= 0; high--) {
		whole_life(LINUX, high);
		cases();
	}
	scene = "copying";
	whole_life(LINUX, 1);
	work(150 * times, LINUX);
	rests();
	whole_life(LINUX, 0);
	work(15 * times, LINUX);
	rests();
	scene = "looked into";
	whole_life(LINUX, 1);
	looked_into(100 * times);
	whole_life(LINUX, 0);
	looked_into(30 * times);
	scene = "paused";
	whole_life(LINUX, 1);
	paused(400 * times);
	scene = "stands still";
	stands_still();
	scene = "swallowed";
	swallowed();
	scene = "broken controller";
	broken_controller();
	scene = "interrupted";
	interrupted(60 * times);
	scene = "cut off";
	cut_off();
	scene = "ended";
	ended(10 * times);
	scene = "an alarm";
	sings = 30;
	longest = sang = 0;
	whole_life(LINUX, 1);
	work(150 * times, LINUX);
	rests();
	paused(100 * times);
	whole_life(LINUX, 0);
	work(15 * times, LINUX);
	interrupted(40 * times);
	ended(10 * times);
	CHECK(sang > 100 * times && longest < 1e6, "it rings, and soon");
	sings = 0;
	scene = "failing";
	failing();
	scene = "locked";
	locked();
	scene = "ejected";
	ejected();
	scene = "careless";
	whole_life(LINUX, 1);
	careless(20);
	scene = "nonsense";
	nonsense(400 * times);
	CHECK(simple(0, 0x1b, 3) != DEAD && simple(1, 0x1b, 3) != DEAD, "taken in, if it was ejected");
	work(20, LINUX);
	rests();
	scene = "speed";
	whole_life(LINUX, 1);
	double s[4] = { speed(0, 0, 240), speed(0, 1, 240), speed(1, 0, 240), speed(1, 1, 240) };
	printf("MB/s: own storage %.1f read, %.1f written; card %.1f, %.1f\n", s[0], s[1], s[2], s[3]);
	CHECK(s[0] > .9 * 16384 / own_read && s[1] > .95 * 16384 / own_write, "as fast as the flash");
	CHECK(s[2] > .9 * 16384 / (card_find + 16.384 * card_kb) && s[3] > .9 * 16384 / (card_find + card_busy + 16.384 * card_kb), "as fast as the card");
	rests();
	CHECK(vanished == vanishes, "USB went off and on");
	CHECK(!uh_complaints, uh_complaint);
	CHECK(!uh_astray, "memory that is not there");
	printf("%.0f s\n%s: USB drive\n", us / 1e6, fails ? "FAILED" : "all passed");
	return fails != 0;
}
