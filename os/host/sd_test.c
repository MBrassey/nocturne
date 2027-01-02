/* The microSD card's driver on a model of the controller, its DMA channel and cards: from 1 GB to 2 TB, with contacts that take no fast
 * clock, with errors now and then, worn out inside, knocked so that its contacts are away for a moment, and pulled out, while the processor's
 * speed changes. What is read must be what is on the card; a good card has to be as fast as the player can be, an old one as fast as all are,
 * and one that is not good must still work. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "sd.h"
#include "crash.h"

struct record sim_record;
static int fails, worse;
#define CHECK(c, m) do { if (!(c)) { printf("FAIL %s:%d %s\n", __FILE__, __LINE__, m); fails++; } } while (0)

static uint64_t t; /* in 96ths of a microsecond */
static uint32_t pll = 0x80 | 16, rmu = ~0u;
#include "sdhw.h"
static int speeds; /* so often the processor's has changed */
static int shakes; /* percent of what is done that begins with a knock */

volatile uint32_t *sim_reg(uint32_t a)
{
	static uint32_t other[4];
	static int i;
	t += 10 + (uint32_t)rand() % 10;
	uint32_t *is = card_reg(a);
	return is ? is : a == 0xc0000000 ? &rmu : a == 0xc0000110 ? &pll : &other[i++ & 3];
}

uint32_t clock_ms(void) { return (uint32_t)(t / 96000); }
uint32_t cycles(void)
{
	t += 1000; /* the driver looks at a register 256 times in between */
	go_on();
	return (uint32_t)t;
}
void delay(uint32_t u) { t += u * 56000ull; }
void wdt_feed(void) /* as go() in speed.c */
{
	if (!(dma[1] & 1) && !(clk & 0x300) && !(rand() % 4)) {
		uint32_t was = pll;
		pll = 0x80 | (uint32_t[]){ 16, 24, 32 }[rand() % 3];
		speeds += pll != was;
	}
}
void player_fill(void) {}


/* In the next two milliseconds the contacts go away, for some time */
static void knock(uint32_t most_ms)
{
	away[0] = t + (uint32_t)rand() % (2000 * 96);
	away[1] = away[0] + 96000ull / 10 + (uint64_t)((uint32_t)rand() % (most_ms * 1000)) * 96;
}

static int start(int large, uint32_t sectors, uint32_t limit, int percent)
{
	memset(&card, 0, sizeof(card));
	away[0] = away[1] = dead = 0;
	card.in = 1;
	card.large = large;
	card.sectors = sectors;
	card.limit = limit;
	card.rules = sectors > 2 * 1024 * 1024;
	card.can = card.rules && old != 1;
	card.percent = percent;
	card.maker = (int[]){ 0x03, 0x1b, 0x74, 0x09, 0x27 }[rand() % 5];
	card.counts = card.rules ? rand() % 3 : CANNOT;
	if (card.counts && (card.maker == 0x09 || card.maker == 0x27))
		card.counts = HANGS;
	slow_at_first = rand() % 5;
	return sd_init();
}

/* Reads and writes anywhere. Returns how many did not work. */
static int use(int times)
{
	static uint8_t buf[64 * 512] __attribute__((aligned(4))), was[KEPT][512];
	int bad = 0;
	for (int i = 0; i < times; i++) {
		if (rand() % 100 < shakes)
			knock(140);
		uint32_t n = rand() % 3 ? 1 + (uint32_t)rand() % 8 : 1 + (uint32_t)rand() % 64, lba = ((uint32_t)rand() << 1 ^ (uint32_t)rand()) % (card.sectors - n);
		if (rand() % 3) {
			memset(buf, 0xee, sizeof(buf));
			if (sd_read(lba, n, buf)) {
				bad++;
				continue;
			}
			for (uint32_t k = 0; k < n; k++)
				if (memcmp(buf + k * 512, store[(lba + k) % KEPT], 512))
					worse++;
		} else {
			memcpy(was, store, sizeof(store));
			for (uint32_t k = 0; k < n * 512; k++)
				buf[k] = (uint8_t)rand();
			if (sd_write(lba, n, buf)) {
				bad++;
				continue;
			}
			for (uint32_t k = 0; k < n; k++)
				memcpy(was[(lba + k) % KEPT], buf + k * 512, 512);
			worse += memcmp(was, store, sizeof(store)) != 0;
		}
	}
	CHECK(!worse, "the wrong data, and nobody noticed");
	return bad;
}

/* One piece after the other, now and then from somewhere else, the other way, with a rest, or with an ordinary transfer in between. What was
 * written has to be there when sd_end() says so. Returns how often it did not. */
static int flow(int times)
{
	static uint8_t buf[64 * 512] __attribute__((aligned(4))), should[KEPT][512], sure[KEPT];
	int bad = 0, write = 0;
	uint32_t lba = 0;
	memcpy(should, store, sizeof(store));
	memset(sure, 1, sizeof(sure));
	for (int i = 0; i < times; i++) {
		if (rand() % 100 < shakes)
			knock(140);
		uint32_t n = rand() % 3 ? 32 : 1 + (uint32_t)rand() % 64;
		int ends = !(rand() % 24), plain = !(rand() % 24), failed;
		if (!(rand() % 12) || lba + 64 > card.sectors) {
			lba = ((uint32_t)rand() << 1 ^ (uint32_t)rand()) % (card.sectors - 64);
			write = rand() & 1;
		}
		write ^= !(rand() % 12);
		if (!(rand() % 12))
			t += (uint64_t)rand() % 96000000;
		for (uint32_t k = 0; k < n * 512; k++)
			buf[k] = write ? (uint8_t)rand() : 0xee;
		if (!(rand() % 40))
			CHECK(sd_here() == card.in, "a look at the card in between");
		failed = !plain ? sd_flow(lba, n, buf, write) : write ? sd_write(lba, n, buf) : sd_read(lba, n, buf);
		for (uint32_t k = 0; k < n; k++) {
			uint32_t at = (lba + k) % KEPT;
			if (write) {
				memcpy(should[at], buf + k * 512, 512);
				sure[at] = !failed;
			} else if (!failed && sure[at] && !card.worn && memcmp(buf + k * 512, store[at], 512)) {
				worse++;
			}
		}
		bad += failed;
		lba += n;
		if (!ends && i < times - 1)
			continue;
		if (sd_end()) { /* nobody knows what of it is there */
			bad++;
			memcpy(should, store, sizeof(store));
			memset(sure, 1, sizeof(sure));
		}
		for (uint32_t k = 0; k < KEPT; k++)
			worse += sure[k] && memcmp(should[k], store[k], 512);
		CHECK(!sd_end(), "it is said only once");
	}
	CHECK(!worse, "the wrong data, and nobody noticed: one after the other");
	return bad;
}

/* A knock that takes the supply away for a moment. The card has to be started anew, and nobody is to notice: only if something was written in an open
 * transfer before, it is said that this may be lost. But if the card had rested for long, or if it is another one, that is for others to know. */
static void no_supply(void)
{
	static uint32_t mine[64 * 128];
	static uint8_t should[KEPT][512];
	uint32_t at = 5000 + (uint32_t)rand() % 5000, n = 1 + (uint32_t)rand() % 64;
	int before = 0, write = rand() & 1, flows = rand() & 1, rested = !(rand() % 4), another = !(rand() % 4), same = !rested && !another, r = 0;
	CHECK(!start(1, 64 * 1024 * 1024, 50000, 0) && !use(1 + rand() % 4) && !flow(1 + rand() % 4) && !sd_end(), "all is well");
	uint32_t id = sd_id;
	memcpy(should, store, sizeof(store));
	if (rested) {
		t += 2500 * 96000ull;
		away[0] = t;
		away[1] = t + (uint32_t)rand() % (20 * 96000);
	} else {
		knock(20);
	}
	dead = card.sectors - 8 * 1024 * 1024 * (uint32_t)another;
	uint64_t t0 = t;
	if (!(rand() % 4)) { /* nothing is under way */
		t = away[0];
	} else {
		for (int k = 0; !r && (dead || !k); k++, before++, at += flows ? n : 0) {
			CHECK(at + n < 5000 + 100000, "the supply never went away");
			for (uint32_t w = 0; w < n * 128; w++)
				mine[w] = write ? (uint32_t)rand() : 0;
			r = flows ? sd_flow(at, n, mine, write) : write ? sd_write(at, n, mine) : sd_read(at, n, mine);
			for (uint32_t s = 0; s < n; s++) {
				CHECK(write || r || !memcmp(mine + s * 128, should[(at + s) % KEPT], 512), "with the right data");
				if (write)
					memcpy(should[(at + s) % KEPT], r ? store[(at + s) % KEPT] : (uint8_t *)(mine + s * 128), 512);
			}
		}
		CHECK(!(r && same) && t - t0 < 4000 * 96000ull, "it goes on where it was, and that does not take long");
		int inside = before - !card.forgot > 0; /* the last piece came once more, unless it happened only after that */
		int lost = sd_end();
		CHECK(lost <= (write && flows && inside), "nothing is lost if nothing was in an open transfer");
		CHECK(lost || !memcmp(should, store, sizeof(store)), "something is, and nobody has said so");
	}
	memcpy(should, store, sizeof(store));
	for (int k = r && !same ? 0 : 9; k < 6; k++) {
		CHECK(k & 2 ? sd_flow(at, 32, mine, k & 1) : k & 1 ? sd_write(at, 32, mine) : sd_read(at, 32, mine), "what is meant for a card that has gone is not for the next one");
		CHECK(!memcmp(should, store, sizeof(store)), "and nothing is written into that");
	}
	sd_end();
	CHECK(sd_here() == same, "is it there, as it was?");
	if (!same) {
		CHECK(!sd_init() && (sd_id == id) == !another, "it can be started as always");
		sd_end();
	}
	CHECK(!use(3) && !flow(3) && !sd_end(), "and works as before");
}

/* The answer to the last 12 does not arrive, from a good card and from one that has not kept what came last: only then nobody knows what is there, and
 * that has to be said. If the card has not even heard it, it is said once more, and nothing is lost. */
static void last_words(void)
{
	static uint32_t block[4][32 * 128];
	int needless = 0;
	for (int i = 0; i < 1200; i++) {
		int plain = i & 1, worn = i >> 1 & 1, how = i / 4 % 4, n = plain ? 1 : 1 + rand() % 4, bad = 0, there = 1;
		uint32_t at = 1000 + 32 * (uint32_t)(rand() % 80);
		CHECK(!start(1, 64 * 1024 * 1024, 50000, 0) && !sd_end(), "a good card");
		for (int k = 0; k < n; k++) {
			for (int w = 0; w < 32 * 128; w++)
				block[k][w] = (uint32_t)rand();
			if (k == n - 1) {
				card.worn = 100 * worn;
				unheard = how == 1 ? 1 + rand() % 2 : 0;
				mute = how > 1 ? how - 1 : 0;
			}
			bad |= plain ? sd_write(at + 32 * (uint32_t)k, 32, block[k]) : sd_flow(at + 32 * (uint32_t)k, 32, block[k], 1);
		}
		bad |= sd_end();
		for (uint32_t k = 0; k < (uint32_t)n * 32; k++)
			there &= !memcmp(store[(at + k) % KEPT], block[k / 32] + k % 32 * 128, 512);
		CHECK(there || bad, "not kept, and nobody has said so");
		CHECK(!worn || !there, "this one does not keep anything");
		needless += there && bad;
		CHECK(!there || !bad || (how > 1 && !plain), "all is there, and what was said arrived, or came once more");
		mute = unheard = 0;
	}
	CHECK(needless, "an answer that did not arrive counts");
	for (int i = 0; i < 100; i++) {
		CHECK(!start(1, 64 * 1024 * 1024, 50000, 0), "a good card");
		away[0] = t;
		away[1] = t + 96000 * 5;
		CHECK(!sd_flow(1000, 32, block[0], 1) && !sd_flow(1032, 32, block[1], 1) && !sd_end() && !memcmp(store[1000], block[0], 512),
			"not even the first piece was heard at first, so nothing of what there was before it is lost");
	}
}

/* One that can count, or says so */
static int start_counting(int counts)
{
	CHECK(!start(1, 64 * 1024 * 1024, 50000, 0), "a good card");
	card.maker = 0x03;
	card.counts = counts;
	return sd_init();
}

/* While something is read the contact of a data line is away for 30 to 300 us, up to three times one shortly after the other: it does not get better by
 * itself while the player tries again. Whole blocks can go by meanwhile */
static void gone_by(void)
{
	static uint32_t block[64 * 128];
	int seen = 0, late = 0;
	for (int i = 0; i < 1600; i++) {
		if (!(i % 40))
			CHECK(!start_counting(COUNTS), "a card that can count");
		uint32_t n = 1 + (uint32_t)rand() % (rand() & 1 ? 8 : 64), at = (uint32_t)rand() % 60000, r0 = sd_retries;
		CHECK(!sd_read(at, 8, block) && sd_retries == r0, "nothing is in the way of this one");
		gap = (double[]){ 1.7, 20, 100 }[rand() % 3];
		breaks_in(n);
		burst = rand() % 3;
		uint64_t t0 = t;
		CHECK(!sd_read(at, n, block), "it can be read");
		burst = 0;
		gone[1] = 0;
		for (uint32_t s = 0; s < n; s++)
			worse += memcmp(block + s * 128, store[(at + s) % KEPT], 512) != 0;
		seen += sd_retries != r0;
		late += t - t0 > 500 * 96000ull;
	}
	CHECK(!worse, "blocks went by, and nobody noticed");
	CHECK(seen > 500 && late > 30, "by the checksum, or by one that is missing at the end");
	/* A computer reads on and on. Until there is an error nobody can know; from then on each piece is counted */
	int breaks = 0, wrong = 0;
	for (int i = 0; i < 40; i++) {
		CHECK(!start_counting(COUNTS), "a card that can count");
		uint32_t r0 = sd_retries, at = (uint32_t)rand() % 60000;
		gap = (double[]){ 1.7, 20, 100 }[i % 3];
		for (int k = 0; k < 60; k++, at += 32) {
			int known = sd_retries != r0;
			if (k % 3 == 2) {
				breaks_in(32);
				breaks += known;
			}
			CHECK(!sd_flow(at, 32, block, 0), "it can be read");
			gone[1] = 0;
			for (uint32_t n = 0; known && n < 32; n++)
				wrong += memcmp(block + n * 128, store[(at + n) % KEPT], 512) != 0;
		}
		CHECK(!sd_end(), "and that is all");
	}
	gap = 1.7;
	CHECK(breaks > 500 && !wrong, "after the first error no block goes by unnoticed in the open transfers, either");
	for (int counts = LIES; counts <= ONLY_ONE; counts += ONLY_ONE - LIES) {
		uint32_t r0 = sd_retries;
		CHECK(!start_counting(counts) && !use(300) && sd_retries - r0 == (counts == LIES ? 0 : 5), "one that cannot do what it says is found out");
		CHECK(moved_at > 45000 || counts != LIES, "and is as fast as any other");
	}
	/* Each try with a block that never comes takes a second. The last one goes without counting, and has to come, however long the others took */
	CHECK(!start_counting(COUNTS) && !use(30), "one that can");
	uint32_t r0 = sd_retries;
	card.counts = ONLY_ONE;
	CHECK(!use(300) && sd_retries - r0 == 3 + 5, "until it cannot any more: nothing fails for good");
}

/* All that happens by chance is the same each time; with a number behind the name of the test it is something else */
int main(int argc, char **argv)
{
	srand(argc > 1 ? (unsigned)atoi(argv[1]) : 1);
	for (int i = 0; i < KEPT; i++)
		for (int k = 0; k < 512; k++)
			store[i][k] = (uint8_t)rand();

	CHECK(!start(1, 1000 * 1024 * 1024, 50000, 0) && sd_sectors == 1000 * 1024 * 1024, "512 GB");
	uint32_t r0 = sd_retries;
	uint64_t t0;
	CHECK(!use(3000) && sd_retries == r0, "a good card has no errors");
	CHECK(khz() >= 20000, "and is as fast as it can be");
	static uint32_t block[128 * 128];
	t0 = t;
	CHECK(!sd_read(4000, 128, block), "64 KB");
	printf("64 KB in %.1f ms\n", (double)(t - t0) / 96000);
	CHECK(t - t0 < 7 * 48000 && moved_at > 45000, "in 3.5 ms");
	for (int write = 0; write < 2; write++) {
		t0 = t;
		for (uint32_t i = 0; i < 256; i++)
			CHECK(!(write ? sd_write(i * 32, 32, block) : sd_read(i * 32, 32, block)), "4 MB in pieces of 16 KB");
		uint64_t each = t - t0;
		t0 = t;
		for (uint32_t i = 0; i < 256; i++)
			CHECK(!sd_flow(i * 32, 32, block, write), "the same in one go");
		CHECK(!sd_end(), "and all of it is there");
		printf("%s 4 MB in pieces of 16 KB: %.1f MB/s, in one go %.1f\n", write ? "writing" : "reading", 4096 * 1024 / ((double)each / 96), 4096 * 1024 / ((double)(t - t0) / 96));
		CHECK((double)(t - t0) / 96 < 4096 * 1024 / 20., "20 MB a second at least");
	}
	CHECK(!flow(6000) && sd_retries == r0, "a good card has no errors with that either");

	for (busy_us = 100000; busy_us < 3000000; busy_us = busy_us * 2 + 90000) {
		CHECK(!start(1, 1000 * 1024 * 1024, 50000, 0), "a card that tidies up before it goes on");
		r0 = sd_retries;
		CHECK(!flow(60) && sd_retries == r0, "has kept everything, and that is what is said");
	}
	busy_us = 900;

	CHECK(!start(1, 3907u << 20, 50000, 0) && sd_sectors == 3907u << 20, "2 TB");
	CHECK(!use(3000) && sd_retries == r0 && moved_at > 45000 && speeds > 100, "to its very end, while the processor changes its speed");
	CHECK(!flow(3000) && sd_retries == r0, "one after the other, too");
	card.sectors = 0;
	CHECK(!sd_init() && sd_sectors > 0xffff0000u, "one that says that it has 4,294,967,296 sectors");

	for (old = 2; old; old--)
		CHECK(!start(1, 1000 * 1024 * 1024, 50000, 0) && !use(3000) && !flow(3000) && moved_at <= 25000 && moved_at > 20000, "a card that takes 25 MHz and no more");
	CHECK(!start(1, 1000 * 1024 * 1024, 30000, 0), "contacts that are good enough for 24 MHz, but not for 48");
	r0 = sd_retries;
	CHECK(!use(3000) && sd_retries - r0 == 1 && moved_at <= 25000 && moved_at > 20000, "are found out by the first error");
	for (int i = 0; i < 40; i++) {
		CHECK(!start(1, 1000 * 1024 * 1024, 30000, 0), "the same contacts");
		r0 = sd_retries;
		CHECK(!flow(200) && sd_retries - r0 == 1 && moved_at <= 25000, "and nothing of a transfer that was open is lost");
	}
	CHECK(!start(1, 1000 * 1024 * 1024, 50000, 0) && !use(9) && moved_at > 45000, "after a new start it is tried once more");

	CHECK(!start(0, 3900 * 512, 50000, 0) && sd_sectors == 3900 * 512, "1 GB, counted in bytes");
	CHECK(!use(3000) && !flow(3000), "a small card");

	CHECK(!start(1, 64 * 1024 * 1024, 10000, 0), "a worn contact");
	r0 = sd_retries;
	CHECK(!use(3000), "takes a slower clock");
	CHECK(khz() <= 10000 && sd_retries - r0 < 9, "and keeps it");

	CHECK(!start(1, 64 * 1024 * 1024, 50000, 2), "errors now and then");
	uint32_t e0 = sd_errors;
	CHECK(khz() >= 20000, "fast again after a new start");
	CHECK(!use(3000) && !flow(3000) && sd_errors == e0, "are repaired");

	CHECK(!start(1, 64 * 1024 * 1024, 50000, 0), "knocked now and then");
	e0 = sd_errors;
	for (shakes = 3; shakes < 100; shakes += 30)
		CHECK(!use(1500) && !flow(1500) && sd_errors == e0, "it waits until the contacts are back, and nothing of what it has taken is lost");
	shakes = 0;
	for (int i = 0; i < 600; i++)
		no_supply();

	last_words();
	gone_by();

	for (int percent = 5; percent <= 100; percent += 95) {
		CHECK(!start(1, 64 * 1024 * 1024, 50000, 0), "worn out");
		card.worn = percent;
		int bad = use(1000);
		CHECK(percent < 100 ? bad < 20 : bad > 200, "what it could not keep is written again, or it is said");
		bad = flow(1000);
		CHECK(bad > (percent < 100 ? 5 : 30), "and in one go it is always said at the end");
		card.percent = 3;
		flow(3000);
		card.worn = card.percent = 0;
		CHECK(!use(300) && !flow(300), "and what it said about that is over");
	}

	CHECK(!start(1, 64 * 1024 * 1024, 50000, 0) && sd_here(), "there");
	card.in = 0;
	t0 = t;
	CHECK(use(1) && !sd_here(), "gone");
	CHECK(t - t0 < 5000 * 96000ull, "which does not take long");
	t0 = t;
	CHECK(sd_init() && !sd_sectors, "nothing there");
	CHECK(t - t0 < 5000 * 96000ull, "nor does that");
	for (int i = 0; i < 60; i++) {
		CHECK(!start(1, 32 * 1024 * 1024, 50000, 0) && !flow(1 + rand() % 40), "another one");
		int write = rand() & 1, writes = write && !sd_flow(1000, 32, block, 1);
		card.in = rand() & 1;
		t0 = t;
		if (card.in)
			CHECK(!sd_init(), "started anew while a transfer is open");
		else
			CHECK(sd_flow(1032, 32, block, write), "pulled out while a transfer is open");
		CHECK(sd_end() == (writes && !card.in), "and what had been written before may be lost");
		CHECK(t - t0 < 6000 * 96000ull, "none of that takes long");
	}
	printf("%s: microSD card\n", fails ? "FAILED" : "all passed");
	return fails != 0;
}
