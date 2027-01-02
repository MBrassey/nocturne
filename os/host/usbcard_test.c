/* The card as a drive at a computer, from one end to the other: usbdisk.c on the card's real driver (sd.c), with the models of both controllers.
 * usbdisk_test.c and sd_test.c try each of the two alone, and much harder; but what one does when something goes wrong has to fit the other. So a
 * computer copies here, and meanwhile the card is knocked, loses its supply, is pulled out and put back, is exchanged, is worn out, or has errors on
 * its wires; and now and then the cable comes out. The rule: what a SYNCHRONIZE CACHE, an eject or anything else that asks for it has called well is in
 * the card. What is not there the player says: to the computer, or if there is none any more on its screen. And nothing that was meant for one card
 * gets into another. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "crash.h"
#include "library.h"
#include "nand.h"
#include "sd.h"
#include "usbdev.h"
#include "usbdisk.h"

static int fails, step;
static const char *scene = "";
#define CHECK(c, m) do { if (!(c) && fails++ < 20) printf("FAIL %s:%d %s (%s %d)\n", __FILE__, __LINE__, m, scene, step), fflush(stdout); } while (0)

static uint32_t *rest_of_chip(uint32_t a);
#define MORE_REG rest_of_chip
#include "usbboth.h"
static uint64_t t; /* us, as the model of the card counts it */
#include "sdhw.h"

/* ---- the storages */
#define SECTORS ((uint32_t)KEPT)
#define SHIFT   24 /* the flash's first page begins so many sectors before the storage */
static uint8_t own[SECTORS][512], before[SECTORS][512]; /* before: what was on the last card when another one took its place */
static uint32_t errors; /* that the driver knew of when this step began */
static int changed; /* that one is there now, and the computer has not heard it yet. Every byte is different on it */

/* What is not in the model of the card: how its pads are set, and the switches that all DMA channels have together. One look takes a tenth of a
 * microsecond, as on the player. If it waits for long it is more, or this test would wait as well. */
static uint32_t *rest_of_chip(uint32_t a)
{
	static uint32_t pad, dma_all;
	static double since;
	if (!running)
		since = us;
	pass(us - since > 1000 ? 2 : .1);
	t = (uint64_t)(us * 96);
	uint32_t sectors = card.sectors;
	if (card.percent < 10 && sd_retries > errors + 1) /* not three times in a row: then the driver may give up */
		card.percent = 0;
	uint32_t *is = card_reg(a);
	if (card.sectors != sectors) {
		memcpy(before, store, sizeof(store));
		for (uint32_t i = 0; i < SECTORS; i++)
			for (int k = 0; k < 512; k++)
				store[i][k] ^= 0xff;
		changed = 1;
	}
	return is ? is : a >> 12 == 0xc01c0 ? &pad : a == 0xc0070000 || a == 0xc0070004 ? &dma_all : 0;
}

uint32_t nand_sectors = SECTORS;
uint8_t nand_writes = 1, lcd_sends, disk_copy;
FATFS store_fs[STORES];
int nand_writable(void) { return 1; }
int nand_closed(void) { return 0; }
int nand_flush(void) { return 0; }
uint32_t nand_block(uint32_t lba) { return (lba + SHIFT + 16383) / 16384 * 16384 - SHIFT; }
int nand_read(uint32_t lba, uint32_t n, void *buf)
{
	pass(700);
	memcpy(buf, own[lba], n * 512);
	wdt_feed();
	return 0;
}
int nand_write(uint32_t lba, uint32_t n, const void *buf)
{
	pass(2400);
	memcpy(own[lba], buf, n * 512);
	wdt_feed();
	return 0;
}

/* ---- the player */
int far_key, trial_on;
void (*feed_also)(void);
void codec_lend(void) {}
void player_fill(void) {}
void power_recovery(void) { CHECK(0, "nobody wants USB recovery"); }
void wdt_feed(void)
{
	if (feed_also)
		feed_also();
	usb_poll();
}

static void plays(void)
{
	inside = 1;
	usb_begin();
	for (;;) {
		double from = us;
		while (usb_work() && us - from < 15000)
			;
		pass(300);
		wdt_feed();
		speed_look(); /* without a cable the processor goes slower, and the clock of the card is made of that */
	}
}

/* ---- the computer. How it finds the drives, and what it asks them first, is in usbdisk_test.c */
static int address, high_speed = 1, broken, cut_after = -1; /* so many packets from now on the cable comes out */
static int cut(void)
{
	if (cut_after < 0 || cut_after--)
		return broken;
	cable = address = 0;
	return broken = 1;
}
#include "usbpc.h"

static uint8_t right[2][SECTORS][512], unsure[2][SECTORS]; /* what it believes to be there; 1 = it does not know */
static uint8_t data[128 * 512], got[128 * 512];
static uint32_t size, put_at; /* of the card, as it says; the place where it has written last */
static int owed; /* it has read something from the card that it had not written: so the player has to say that something is lost */
static int well, lost, absent; /* so often everything was in the card; not everything, or it could not be read; there was no card, or another one */
static double longest, excused; /* us that it had to wait for an answer; until then it is right that there is no card, or another one */

static void knows_nothing(void)
{
	memset(unsure[1], 1, sizeof(unsure[1]));
	owed = 0;
}

/* So many sectors are not in the storage as the computer believes */
static int missing(int u)
{
	int n = 0;
	for (uint32_t i = 0; i < SECTORS; i++)
		n += !unsure[u][i] && memcmp(right[u][i], !u ? own[i] : changed ? before[i] : store[i], 512);
	return n;
}

static void all_there(void)
{
	well++;
	CHECK(!owed && !missing(1), "called well, and it is not in the card");
}

/* What came of a command that was given at `from` */
static int answer_to(double from, int u, int r)
{
	if (broken)
		return DEAD;
	longest = wire - from > longest ? wire - from : longest;
	CHECK(r == GOOD || (r == BAD && u), "an answer");
	if (r == BAD && (sense == 0x23a || sense == 0x628)) { /* no card, another card */
		CHECK(us < excused, "the card is there");
		for (uint32_t i = 0; changed && i < sizeof(store); i++)
			if (store[i / 512][i % 512] == before[i / 512][i % 512]) {
				CHECK(0, "something is in this card that was meant for the last one");
				break;
			}
		changed &= sense != 0x628;
		absent++;
		knows_nothing();
	} else if (r == BAD) {
		CHECK(sense == 0x311 || (sense == 0x30c && traffic.failed), "it cannot be read; or it is lost, and the player shows that, too");
		lost++;
	}
	return r;
}
static int says(int u, int op, int c4) { double from = wire; return answer_to(from, u, simple(u, op, c4)); }

static int put(int u, uint32_t from, uint32_t n)
{
	double begins = wire;
	for (uint32_t i = 0; i < n * 128; i++)
		((uint32_t *)(void *)data)[i] = (uint32_t)rand();
	put_at = u ? from : put_at;
	sure = !(rand() % 10);
	int r = answer_to(begins, u, move(u, 1, from * 512 / (uint32_t)block[u], n * 512 / (uint32_t)block[u], data));
	if (r == GOOD)
		memcpy(right[u][from], data, n * 512);
	memset(unsure[u] + from, r != GOOD, n);
	if (r == GOOD && sure && u)
		all_there();
	return r;
}

static int get(int u, uint32_t from, uint32_t n)
{
	double begins = wire;
	int r = answer_to(begins, u, move(u, 0, from * 512 / (uint32_t)block[u], n * 512 / (uint32_t)block[u], got));
	for (uint32_t i = 0; r == GOOD && i < n; i++) {
		if (!unsure[u][from + i] && memcmp(right[u][from + i], got + i * 512, 512)) {
			CHECK(u && !changed && !memcmp(store[from + i], got + i * 512, 512), "something else is read than was written, and not what is there");
			owed = 1;
		}
		memcpy(right[u][from + i], got + i * 512, 512);
		unsure[u][from + i] = 0;
	}
	return r;
}

/* Is everything in the card? 0x35, 0x2f, or 0x1e: may it be taken away? 0x1b: it is ejected as well, and that is the last word about it. */
static int kept(int op)
{
	int r = says(1, op, op == 0x1b ? 2 : 0);
	if (r == GOOD)
		all_there();
	else if (op == 0x1b)
		knows_nothing();
	return r;
}

/* It has heard that something is wrong, or that the card is another one. It begins again with what is there now. */
static void afresh(void)
{
	static const uint8_t how_large[10] = { 0x25 };
	uint8_t b[8] = { 0 };
	int tries = 0;
	kept(0x1b);
	while (!broken && ++tries < 60 && (says(1, 0x1b, 3) != GOOD || says(1, 0, 0) != GOOD || says(1, 0x35, 0) != GOOD || command(1, how_large, 10, 1, 8, b) != GOOD))
		live(250);
	if (broken || tries == 60) {
		CHECK(broken, "the card is there again");
		return;
	}
	size = gib(b) + 1;
	if (changed) { /* the player does not know it yet itself */
		knows_nothing();
		return;
	}
	CHECK(size == card.sectors, "this card");
	memcpy(right[1], store, sizeof(store));
	memset(unsure[1], owed = 0, sizeof(unsure[1]));
	traffic.failed = 0; /* the next time it has to show it, too */
	get(1, put_at < size - 128 ? put_at : size - 128, 128); /* what has become of the last one? */
}

/* A computer that finds the drives knows nothing of what was there before, and not of another card either. */
static void finds(void)
{
	uint8_t b[18];
	knows_nothing();
	changed &= drives[1].all != card.sectors;
	cable = 1;
	cut_after = -1;
	for (int there = 0; there < 100; live(1))
		there = uh_plugged() ? there + 1 : 0;
	uh_reset(1);
	address = broken = 0;
	live(12);
	CHECK(ask(0x80, 6, 0x100, 0, 18, b) == 18, "what it is");
	CHECK(!ask(0, 5, 17, 0, 0, 0), "its number");
	address = 17;
	live(3);
	CHECK(!ask(0, 9, 1, 0, 0, 0), "configured");
	toggle_to = toggle_from = 0;
	CHECK(says(0, 0, 0) == GOOD, "the player's own drive");
	afresh();
}

/* The cable came out, and the player goes on alone with what it has: all that the computer believes to be there gets into the card, or the player shows
 * that it does not. Then it is plugged in again. */
static void alone(void)
{
	for (int i = 0; i < 20000 && (traffic.busy || i < 300); i++)
		live(1);
	CHECK(!traffic.busy, "it comes to an end");
	CHECK(traffic.failed || (!owed && !missing(1)), "something is missing in the card, and nobody hears of it");
	lost += traffic.failed;
	finds();
}

/* ---- what happens to the card */
enum { KNOCKED, NO_SUPPLY, PULLED_OUT, EXCHANGED, WORN, ERRORS, TOO_MANY };
static int times_away, silence; /* ms: so long does the computer wait after its next transfer */
/* It has no contact for so long. back: 0, or its supply is away as well, and a card with so many sectors is there after that */
static void leaves(double in_us, double for_us, uint32_t back)
{
	double from = us + in_us;
	if (us * 96 < away[1])
		return;
	if (for_us > 130000 || from < away[1] / 96. + 400000 || (back && back != card.sectors)) /* more than the player has to get over, or twice in a row */
		excused = from + for_us + 15e6;
	away[0] = (uint64_t)(from * 96);
	away[1] = away[0] + (uint64_t)(for_us * 96);
	dead = back;
	times_away++;
}

static void happens(int what)
{
	double in = rand() % 30000, moment = 100 + rand() % (rand() % 2 ? 5000 : 120000);
	busy_us = rand() % 4 ? 900 : 60000;
	card.worn = what == WORN && !(rand() % 8) ? 30 : 0;
	mute = card.worn && rand() % 2 ? 1 + rand() % 2 : 0; /* nobody hears what it says about that */
	card.percent = what == ERRORS ? 5 : what == TOO_MANY && !(rand() % 10) ? 60 : 0;
	errors = sd_retries;
	silence = !(rand() % 5) ? rand() % 200 : 0;
	if (what == TOO_MANY && card.percent)
		excused = us + 8e6;
	if ((what == KNOCKED || what == NO_SUPPLY) && !(rand() % 6))
		leaves(in, moment, what == KNOCKED ? 0 : card.sectors);
	if (what == PULLED_OUT && !(rand() % 20))
		leaves(in, 2e5 + rand() % 6000000, card.sectors);
	if (what == EXCHANGED && !changed && !(rand() % 10))
		leaves(in, 2e4 + rand() % (rand() % 4 ? 300000 : 3000000), card.sectors == SECTORS ? SECTORS / 4 * 3 : SECTORS);
	if ((what == PULLED_OUT || what == EXCHANGED) && us * 96 < away[1] && rand() % 2)
		silence = rand() % 6000;
}

/* The computer copies to both drives, and from them. Now and then it wants to know whether everything is there, perhaps after a while. */
static int works(void)
{
	static const uint8_t asks[8] = { 0x35, 0x35, 0x35, 0x35, 0x2f, 0x1e, 0x1b, 0x1b };
	static uint32_t from;
	uint32_t n = 2u * (1 + (uint32_t)rand() % 60);
	int u = rand() % 8 != 0, r;
	if (rand() % 3 == 0 || from + n > size)
		from = 2u * ((uint32_t)rand() % ((size - n) / 2));
	r = !(rand() % 10) ? GOOD : rand() % 4 ? put(u, from, n) : get(u, from, n);
	from += n;
	if (r == GOOD)
		live(silence);
	if (r == GOOD && (silence > 200 || !(rand() % 4)))
		r = kept(asks[rand() % 8]);
	if (r == GOOD && (drives[1].out || !(rand() % 10)))
		r = says(1, 0x1b, 3);
	return r;
}

static const char *only; /* this scene */
static int copies(const char *name, int what, int times)
{
	uint32_t tries = sd_retries;
	if (only && strcmp(only, name))
		return 0;
	scene = name;
	well = lost = absent = times_away = 0;
	longest = 0;
	for (step = times; step; step--) {
		happens(what);
		if (!(rand() % 50))
			cut_after = rand() % 300;
		int r = works();
		if (r != GOOD && !broken)
			afresh();
		if (broken)
			alone();
	}
	happens(-1);
	away[1] = dead = 0;
	live(4000); /* by then the player has seen what is there */
	afresh();
	CHECK(!changed, "the card that is there");
	CHECK(says(0, 0x35, 0) == GOOD && !missing(0), "the player's own drive has all that was meant for it");
	CHECK(longest < 20e6, "no computer waits longer than that");
	printf("%s: away %d times, tried again %u times; well %d, lost %d, no card or another one %d; no answer took more than %.1f s\n", name, times_away,
		sd_retries - tries, well, lost, absent, longest / 1e6);
	fflush(stdout);
	return 1;
}

/* usbcard_test [TIMES [SEED [SCENE]]] */
int main(int argc, char **argv)
{
	int times = argc > 1 ? atoi(argv[1]) : 1;
	srand(argc > 2 ? (unsigned)atoi(argv[2]) : 1);
	only = argc > 3 ? argv[3] : 0;
	for (int i = 0; i < KEPT; i++)
		for (int k = 0; k < 512; k++)
			store[i][k] = (uint8_t)rand(), own[i][k] = (uint8_t)rand();
	own[0][11] = 0; /* blocks of 1024 bytes */
	own[0][12] = 4;
	memcpy(right[0], own, sizeof(own));
	card.in = card.large = card.rules = card.can = 1;
	card.sectors = SECTORS;
	card.limit = 50000;
	card.maker = 3;
	card.counts = COUNTS;
	both(plays);
	finds();
	if (copies("knocked", KNOCKED, 1000 * times))
		CHECK(!lost && !absent, "nobody has to know");
	if (copies("no supply", NO_SUPPLY, 1000 * times))
		CHECK(lost > 20 * times, "what was lost with it is said");
	if (copies("pulled out", PULLED_OUT, 1000 * times))
		CHECK(absent > 10 * times, "the computer hears of it");
	if (copies("exchanged", EXCHANGED, 1000 * times))
		CHECK(absent > 10 * times, "the computer hears of it");
	if (copies("worn out", WORN, 1000 * times))
		CHECK(lost > 20 * times && !absent, "what it did not keep is said");
	if (copies("errors", ERRORS, 1000 * times))
		CHECK(!lost && !absent, "are repaired");
	if (copies("too many", TOO_MANY, 700 * times))
		CHECK(lost > 20 * times, "what they have cost is said");
	CHECK(!uh_complaints, uh_complaint);
	CHECK(!uh_astray, "memory that is not there");
	printf("%.0f s\n%s: the card as a drive\n", us / 1e6, fails ? "FAILED" : "all passed");
	return fails != 0;
}
