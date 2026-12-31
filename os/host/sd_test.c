/* The microSD card's driver on a model of the controller, its DMA channel and cards: large and small, with a worn contact
 * that takes no fast clock, with errors now and then, worn out inside, and pulled out. What is read must be what is on the card; a good card
 * has to be as fast as every card can be, and one that is not must still work. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "sd.h"
#include "crash.h"

struct record sim_record;
static int fails, worse;
#define CHECK(c, m) do { if (!(c)) { printf("FAIL %s:%d %s\n", __FILE__, __LINE__, m); fails++; } } while (0)

enum { CTL, GO, STAT, CMD, ARG, RSP, SIZE = 11, COUNT };
enum { NO_ANSWER = 0x10, TIMEOUT = 0x8000, BAD_READ = 2, BAD_WRITE = 4, BAD_ANSWER = 1 };
static uint32_t sd[16], dma[8], clk;
static uint64_t t, until; /* in 96ths of a microsecond */
static int running, slow_at_first;

static struct { /* the card */
	int in, large, percent; /* of transfers that go wrong */
	int worn; /* percent of what it takes without an error and can't keep. Its next answer says so, and no other */
	uint32_t flaw;
	uint32_t sectors, limit; /* the fastest clock it, or its contact, takes, in kHz */
	int state, app, wide;
	uint32_t lba, left;
} card;
#define KEPT 4096 /* sectors it really has; the others are the same again */
static uint8_t store[KEPT][512];

/* The driver knows 32 bits of an address; everything here is close together. */
static uint8_t *at(uint32_t low) { return (uint8_t *)((uintptr_t)store + (uintptr_t)(intptr_t)(int32_t)(low - (uint32_t)(uintptr_t)store)); }

static uint32_t khz(void)
{
	uint32_t k = 24000 / ((clk & 15) + 1);
	return clk & 0x40 ? k / 64 : k;
}

static int unlucky(void) { return khz() > card.limit ? rand() % 4 != 0 : rand() % 100 < card.percent; }

static void answer(uint32_t r)
{
	sd[RSP] = r << 8;
	sd[RSP + 1] = r >> 24;
}

static uint32_t number(void) { return card.large ? sd[ARG] : sd[ARG] >> 9; }

/* What the card says; the time until it has said that, in its clocks. */
static uint32_t command(void)
{
	uint32_t c = sd[CMD], app = card.app, err = 0, how = sd[GO] & 15;
	card.app = 0;
	sd[STAT] = 0;
	if (!how)
		return 100;
	if (!card.in || (c == 8 && !card.large)) {
		sd[STAT] = NO_ANSWER;
		return 200;
	}
	if (c != 8 && c != 55 && c != 41 && c != 2 && c != 3 && card.state < 3) {
		sd[STAT] = NO_ANSWER;
		return 200;
	}
	if (unlucky() && khz() > card.limit)
		err = BAD_ANSWER;
	answer(0x100u | (uint32_t)card.state << 9 | card.flaw);
	card.flaw = 0;
	switch (c) {
	case 55:
		card.app = 1;
		break;
	case 41:
		CHECK(app, "41 without 55");
		if (!slow_at_first--)
			answer(0x80ff8000u | (card.large ? 1u << 30 : 0));
		else
			answer(0x00ff8000u);
		slow_at_first += slow_at_first < 0;
		break;
	case 2:
		for (int i = 0; i < 4; i++)
			sd[RSP + i] = 0x11111111u * (uint32_t)i + card.sectors;
		card.state = 2;
		break;
	case 3:
		answer(0x12340500u);
		card.state = 3;
		break;
	case 9:
		if (card.large) {
			sd[RSP + 1] = (card.sectors / 1024 - 1) << 16;
			sd[RSP + 2] = (card.sectors / 1024 - 1) >> 16;
		} else { /* in pieces of 512 times 512 bytes */
			uint32_t n = card.sectors / 512 - 1;
			sd[RSP + 1] = n << 30 | 7u << 15;
			sd[RSP + 2] = n >> 2 | 9u << 16;
		}
		break;
	case 7:
		CHECK(sd[ARG] >> 16 == 0x1234, "another card's address");
		card.state = 4;
		break;
	case 6:
		CHECK(app && sd[ARG] == 2, "four wires");
		card.wide = 1;
		break;
	case 12:
		card.state = 4;
		break;
	case 17: case 18: case 24: case 25:
		CHECK((sd[CTL] & 3) == 1 && card.wide, "with one wire only");
		CHECK((c == 17 || c == 18) == (how == 4) && (c != 17 && c != 24) == (sd[COUNT] > 1) && sd[SIZE] == 512, "the kind of transfer");
		CHECK(card.state == 4, "the card is still busy with the last one");
		CHECK(!(clk & 0x40) && khz() <= 25000, "no card has to take that clock");
		card.lba = number();
		CHECK(card.lba + sd[COUNT] <= card.sectors, "past the end");
		card.state = how == 4 ? 5 : 6;
		CHECK((dma[1] & 1) && dma[6] == sd[COUNT] * 512, "the DMA is set up first");
		if (unlucky())
			err = how == 4 ? BAD_READ : BAD_WRITE;
		int lost = how != 4 && rand() % 100 < card.worn;
		if (lost)
			card.flaw = (uint32_t[]){ 1u << 19, 1u << 20, 1u << 21, 1u << 26, 1u << 30 }[rand() % 5];
		for (uint32_t i = 0; i < sd[COUNT]; i++) {
			uint8_t *kept = store[(card.lba + i) % KEPT];
			if (how == 4) {
				uint8_t *to = at(dma[4]) + i * 512;
				memcpy(to, kept, 512);
				if (err)
					to[rand() % 512] ^= 1;
			} else if (!err && !(lost && i >= sd[COUNT] / 2)) {
				memcpy(kept, at(dma[2]) + i * 512, 512);
			}
		}
		if (c == 17 || c == 24)
			card.state = 4;
		until += 96 * (uint32_t)(rand() % 700); /* until it has found it */
		dma[1] &= ~1u;
		sd[STAT] = err;
		return sd[COUNT] * 1042; /* four wires: 1024, and the checksum */
	}
	sd[STAT] = err;
	return 200;
}

static void go_on(void)
{
	if ((sd[GO] & 0x80) && !running) {
		CHECK(card.state > 1 || (clk & 0x40), "found at a slow clock");
		until = t;
		until += (uint64_t)command() * 96000 / khz();
		running = 1;
	}
	if (running && t >= until) {
		sd[GO] &= ~0x80u;
		running = 0;
	}
}

volatile uint32_t *sim_reg(uint32_t a)
{
	static uint32_t other[4];
	static int i;
	t += 10 + (uint32_t)rand() % 10;
	go_on();
	if (a >= 0xc0160000 && a < 0xc0160040)
		return &sd[(a - 0xc0160000) / 4];
	if (a >= 0xc0070500 && a < 0xc0070520)
		return &dma[(a - 0xc0070500) / 4];
	if (a == CMU_BASE + 0x14)
		return &clk;
	return &other[i++ & 3];
}

uint32_t cycles(void)
{
	t += 1000; /* the driver looks at a register 256 times in between */
	go_on();
	return (uint32_t)t;
}
void delay(uint32_t u) { t += u * 56000ull; }
void wdt_feed(void) {}
void player_fill(void) {}

static int start(int large, uint32_t sectors, uint32_t limit, int percent)
{
	memset(&card, 0, sizeof(card));
	card.in = 1;
	card.large = large;
	card.sectors = sectors;
	card.limit = limit;
	card.percent = percent;
	slow_at_first = rand() % 5;
	return sd_init();
}

/* Reads and writes anywhere. Returns how many did not work. */
static int use(int times)
{
	static uint8_t buf[64 * 512] __attribute__((aligned(4))), was[KEPT][512];
	int bad = 0;
	for (int i = 0; i < times; i++) {
		uint32_t n = rand() % 3 ? 1 + (uint32_t)rand() % 8 : 1 + (uint32_t)rand() % 64, lba = (uint32_t)rand() % (card.sectors - n);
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

int main(void)
{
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
	CHECK(t - t0 < 7 * 96000, "in 7 ms");

	CHECK(!start(0, 3900 * 512, 50000, 0) && sd_sectors == 3900 * 512, "1 GB, counted in bytes");
	CHECK(!use(3000), "a small card");

	CHECK(!start(1, 64 * 1024 * 1024, 10000, 0), "a worn contact");
	r0 = sd_retries;
	CHECK(!use(3000), "takes a slower clock");
	CHECK(khz() <= 10000 && sd_retries - r0 < 9, "and keeps it");

	CHECK(!start(1, 64 * 1024 * 1024, 50000, 2), "errors now and then");
	uint32_t e0 = sd_errors;
	CHECK(khz() >= 20000, "fast again after a new start");
	CHECK(!use(3000) && sd_errors == e0, "are repaired");

	for (int percent = 5; percent <= 100; percent += 95) {
		CHECK(!start(1, 64 * 1024 * 1024, 50000, 0), "worn out");
		card.worn = percent;
		int bad = use(1000);
		CHECK(percent < 100 ? bad < 20 : bad > 200, "what it could not keep is written again, or it is said");
		card.worn = 0;
		CHECK(!use(300), "and what it said about that is over");
	}

	CHECK(!start(1, 64 * 1024 * 1024, 50000, 0) && sd_here(), "there");
	card.in = 0;
	t0 = t;
	CHECK(use(1) && !sd_here(), "gone");
	CHECK(t - t0 < 5000 * 96000ull, "which does not take long");
	t0 = t;
	CHECK(sd_init() && !sd_sectors, "nothing there");
	CHECK(t - t0 < 5000 * 96000ull, "nor does that");
	CHECK(!start(1, 32 * 1024 * 1024, 50000, 0) && !use(300), "another one");
	printf("%s: microSD card\n", fails ? "FAILED" : "all passed");
	return fails != 0;
}
