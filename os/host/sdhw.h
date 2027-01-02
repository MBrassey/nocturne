/* A model of the microSD card's controller, of its DMA channel and of cards: from 1 GB to 2 TB, new and old ones, with contacts that take no fast
 * clock or are away for a moment, with errors now and then, worn out inside, without their supply, exchanged. It is as strict as cards are, and complains
 * about what a driver must not do. The program that includes it has
 *   t            the time, in 96ths of a microsecond
 *   pll, rmu     registers that are not the card's alone: the clock behind its fast one, and the resets of the chip's parts
 *   CHECK(is, what)
 * and asks card_reg() for every register that the player looks at, after it has let some time go by. */
#ifndef SDHW_H
#define SDHW_H
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "hw.h"

enum { CTL, GO, STAT, CMD, ARG, RSP, SIZE = 11, COUNT };
enum { NO_ANSWER = 0x10, TIMEOUT = 0x8000, BAD_READ = 2, BAD_WRITE = 4, BAD_ANSWER = 1 };
static uint32_t sd[16], dma[8], clk;
static uint64_t until;           /* what runs is over then */
static int old; /* 1 = cards that take 25 MHz and no more, 2 = those that could take more, but do not want to now */
static uint32_t ran_at, moved_at; /* the clock of what runs */
static int running, slow_at_first;
static uint32_t given;           /* what runs */
static uint32_t busy_us = 900;    /* so long is the card busy after a 12 that ends what was written: that of 512 GB that this was measured with */
static uint32_t left;             /* bytes of a transfer that has failed. Until its reset the controller keeps them, and they come in front of the next one */
static uint8_t fifo[512];
static uint64_t away[2];          /* a knock: from here to there the contacts are away, and neither hears anything of the other */
static int unheard, mute;         /* so many 12s it does not hear; it hears the next, but its answer does not arrive (1), or in pieces (2) */
static double gone[2], gap = 1.7; /* us from the first block that is read next: so long is the contact of a data line away; and what lies between two */
static int burst; /* and so many times more, each time among the blocks that are read after that */
static uint32_t dead;             /* it takes the card's supply away, too: so many sectors has the one that is there afterwards */
static uint32_t opened;           /* where the last transfer began: some of what was written since then may not be in the card yet, */
static uint64_t puts_away;        /* and, once that has ended, until this moment */
#define GIVES_UP (63u << 20)      /* clocks that the controller waits for data by itself, measured: 1.376 s at 48 MHz */

static struct { /* the card */
	int in, large, percent; /* of transfers that go wrong */
	int worn; /* percent of what it takes without an error and can't keep. Its next answer says so, and no other */
	uint32_t flaw;
	uint32_t sectors;        /* 0 = 2^32 */
	uint32_t limit;          /* the fastest clock it, or its contact, takes, in kHz */
	int rules, can, fast; /* those of 1.10 or later; 50 MHz; and it has been asked to */
	int unsure; /* its answer to that was damaged: nobody knows. The moment for slow ones is right for it, too (docs/dev/storage.md) */
	int state, app, wide;
	int deaf; /* something came that was not right: it takes no more until it has heard a 12 */
	int missed; /* it has not heard a command */
	int forgot; /* its supply was away, and nobody knows that yet */
	int wrote; /* and is busy after that */
	int maker, counts; /* enum below */
	uint32_t told; /* so many blocks are wanted. That is for the next command only */
	int tried; /* and this is what the driver tries when a card is started: its block goes onto the stack */
	uint32_t lba;
} card;
enum { CANNOT, COUNTS, LIES, HANGS, ONLY_ONE }; /* it can be told how many; it says so, and goes on sending; it says so, and hangs then; or with more than one */
#define KEPT 4096 /* sectors it really has; the others are the same again */
static uint8_t store[KEPT][512];

/* The driver knows 32 bits of an address; sectors are close together, and so is what lies on the stack. */
static uint8_t *near(uint32_t low, const void *other)
{
	return (uint8_t *)((uintptr_t)other + (uintptr_t)(intptr_t)(int32_t)(low - (uint32_t)(uintptr_t)other));
}
static uint8_t *at(uint32_t low) { return near(low, store); }

static uint32_t khz(void)
{
	CHECK(!(clk & 0x100), "no source that is known");
	uint32_t k = (clk & 0x200 ? (pll & 0x7f) * 6000 : 24000) / ((clk & 15) + 1);
	return clk & 0x40 ? k / 64 : k;
}

static int unlucky(void) { return khz() > card.limit ? rand() % 4 != 0 : rand() % 100 < card.percent; }

static void answer(uint32_t r)
{
	sd[RSP] = r << 8;
	sd[RSP + 1] = r >> 24;
}

static uint32_t number(void) { return card.large ? sd[ARG] : sd[ARG] >> 9; }

/* A few bytes about itself, on the wires for data */
static uint32_t tell(const uint8_t *b, uint32_t n)
{
	CHECK((sd[GO] & 15) == 4 && sd[SIZE] == n && sd[COUNT] == 1 && (dma[1] & 1) && dma[6] == n, "asked for in the wrong way");
	CHECK(!(clk & 0x40) && khz() <= (card.fast ? 50000 : 25000), "nor for what it says about itself");
	uint8_t *to = near(dma[4], &n);
	memcpy(to, b, n);
	if (unlucky()) {
		to[(uint32_t)rand() % n] ^= (uint8_t)(1 << rand() % 8);
		sd[STAT] = BAD_READ;
	}
	dma[1] &= ~1u;
	return 200 + 2 * n;
}

static void breaks_in(uint32_t blocks)
{
	gone[0] = (1042e3 / 48000 + gap) * blocks * (rand() % 1000) / 1000;
	gone[1] = gone[0] + 30 + rand() % 270;
}

static void gone_once(void)
{
	gone[1] = 0;
	if (burst > 0) {
		burst--;
		breaks_in(8);
	}
}

/* Blocks of 512 bytes, from where the card is. An error in what it reads is only seen by its checksum. */
static uint32_t blocks(int writes)
{
	CHECK((sd[CTL] & 0x83) == 0x81 && card.wide, "with one wire only");
	CHECK(!(clk & 0x40) && khz() <= (card.fast ? 50000 : 25000), "no card has to take that clock");
	CHECK((uint64_t)card.lba + sd[COUNT] <= (card.sectors ? card.sectors : 1ull << 32) && sd[SIZE] == 512, "past the end");
	CHECK((dma[1] & 1) && dma[6] == sd[COUNT] * 512, "the DMA is set up first");
	CHECK(!card.deaf, "it goes on after an error");
	uint64_t ends = until + (uint64_t)sd[COUNT] * 1042 * 96000 / khz();
	int knocked = away[0] < ends && away[1] > t, err = unlucky() | knocked, lost = writes && rand() % 100 < card.worn;
	card.missed |= knocked;
	if (knocked && dead && !writes) { /* from there on nothing comes any more */
		sd[STAT] = TIMEOUT;
		return GIVES_UP;
	}
	if (lost)
		card.flaw = (uint32_t[]){ 1u << 19, 1u << 20, 1u << 21, 1u << 26, 1u << 30 }[rand() % 5];
	static uint8_t wires[sizeof(fifo) + 128 * 512];
	uint32_t n = sd[COUNT] * 512, had = left, hidden = 0;
	memcpy(wires, fifo, left);
	if (writes)
		memcpy(wires + left, at(dma[2]), n);
	for (uint32_t i = 0; i < sd[COUNT]; i++) {
		/* While the contact of a data line is away the card goes on sending, and the controller waits for the next beginning that it sees. What is
		 * hidden in part has a wrong checksum, and what is hidden as a whole nobody misses, but for one at the end */
		for (double one = 1042e3 / khz(), from; !writes && gone[1] > (from = (i + hidden) * (one + gap)) && gone[0] < from + one; hidden++) {
			if (gone[0] > from || gone[1] < from + one) {
				err = 1;
				break;
			}
		}
		if (card.told && i + hidden >= card.told) {
			gone_once();
			sd[STAT] = TIMEOUT;
			return GIVES_UP;
		}
		uint8_t *kept = store[(card.lba + i + hidden) % KEPT];
		if (!writes) {
			memcpy(wires + left + i * 512, kept, 512);
			if (err)
				wires[left + i * 512 + (uint32_t)rand() % 512] ^= 1;
		} else if (!err && !(lost && i >= sd[COUNT] / 2)) {
			memcpy(kept, wires + i * 512, 512);
		}
	}
	if (!writes)
		memcpy(card.tried ? near(dma[4], &n) : at(dma[4]), wires, n);
	if (err && !left)
		left = 4 + 4 * ((uint32_t)rand() % 32);
	memcpy(fifo, wires + had + n - left, left);
	gone_once();
	card.lba += sd[COUNT] + hidden;
	card.deaf = err;
	card.wrote |= writes;
	dma[1] &= ~1u;
	sd[STAT] = err ? writes ? BAD_WRITE : BAD_READ : 0;
	return sd[COUNT] * 1042; /* four wires: 1024, and the checksum */
}

/* What the card says; the time until it has said that, in its clocks. */
static uint32_t card_says(void)
{
	uint32_t c = sd[CMD], app = card.app, err = 0, how = sd[GO] & 15, told = card.told;
	card.told = 0;
	card.tried &= c == 18;
	if (how == 6 || how == 7) {
		if (!card.in || card.forgot) { /* nobody sends anything, or says that it has come */
			sd[STAT] = how == 6 ? TIMEOUT : BAD_WRITE;
			return how == 6 ? GIVES_UP : 1042;
		}
		CHECK(card.state == (how == 6 ? 5 : 6), "it goes on with a transfer that is not open");
		return blocks(how == 7);
	}
	card.app = 0;
	sd[STAT] = 0;
	if (!how) {
		if (!c)
			card.state = card.fast = card.unsure = card.wide = card.forgot = 0;
		return 100;
	}
	if (!card.in || (c == 8 && !card.large) || (t >= away[0] && t < away[1])) {
		sd[STAT] = NO_ANSWER;
		card.missed |= card.in;
		return 200;
	}
	if (c != 8 && c != 55 && c != 41 && c != 2 && c != 3 && card.state < 3) {
		sd[STAT] = NO_ANSWER;
		return 200;
	}
	CHECK(card.state < 5 || c == 12 || c == 13 || card.missed, "a transfer is still open");
	int not_now = c == 12 ? card.state < 5 : card.state > 4 && c != 13;
	if (not_now || (c == 12 && unheard)) { /* it does not say that, only in its next answer */
		unheard -= !not_now;
		card.flaw |= not_now ? 1u << 22 : 0;
		sd[STAT] = NO_ANSWER;
		return 200;
	}
	if (unlucky() && khz() > card.limit)
		err = BAD_ANSWER;
	if (c == 12 && mute) {
		if (mute == 2)
			answer(0x5a180900);
		err = mute == 2 ? BAD_ANSWER : NO_ANSWER;
		mute = 0;
	} else {
		answer(0x100u | (uint32_t)card.state << 9 | card.flaw);
	}
	card.flaw = 0; /* what it has said it does not say again */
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
			sd[RSP + i] = i == 3 ? (uint32_t)card.maker << 24 | 0x534433 : (0x11111111u * (uint32_t)i + card.sectors) * 2654435761u;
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
		if (app) {
			CHECK(sd[ARG] == 2, "four wires");
			card.wide = 1;
			break;
		}
		if (!card.rules) {
			CHECK(0, "an old card does not know that, and says nothing");
			sd[STAT] = NO_ANSWER;
			return 200;
		}
		CHECK((sd[ARG] & 0x7fffffff) == 0xffff01, "all else stays as it is");
		uint8_t can[64] = { 0, 200, [12] = 0x80, [13] = card.can ? 3 : 1, [16] = card.can && old < 2 ? 1 : 15 };
		CHECK(!(sd[ARG] >> 31) || card.can, "it has said that it cannot");
		uint32_t took = tell(can, 64);
		card.fast |= sd[ARG] >> 31 && card.can && old < 2;
		card.unsure = card.fast && sd[STAT];
		return took;
	case 51:
		CHECK(app, "51 without 55");
		return tell((uint8_t[8]){ card.rules ? 2 : 0, 0x35, 0x80, card.counts ? 3 : 1 }, 8);
	case 23:
		CHECK(card.counts && card.counts != HANGS, "it does not know that, or hangs");
		CHECK(card.state == 4 && sd[ARG], "only while nothing is under way");
		card.told = card.counts == LIES ? 0 : sd[ARG];
		card.tried = sd[ARG] == 1;
		break;
	case 12:
		sd[STAT] = err;
		if (card.wrote)
			puts_away = until += 96ull * busy_us;
		card.state = 4;
		card.deaf = card.wrote = card.missed = 0;
		return 200;
	case 17: case 18: case 24: case 25:
		CHECK((c == 17 || c == 18) == (how == 4) && (c == 18 || c == 25 || sd[COUNT] == 1), "the kind of transfer");
		CHECK(card.state == 4, "the card is still busy with the last one");
		CHECK(!told || (c == 18 && sd[COUNT] == told), "it takes as many as it has said");
		card.lba = opened = number();
		card.state = how == 4 ? 5 : 6;
		until += 96 * (uint32_t)(rand() % (how == 4 ? 300 : 100)); /* until it has found it */
		if (told > 1 && card.counts == ONLY_ONE) {
			sd[STAT] = TIMEOUT;
			return GIVES_UP;
		}
		card.told = c == 17 ? 1 : told;
		uint32_t took_all = blocks(how == 5);
		int done = card.told && !(card.deaf && rand() & 1); /* it has sent all; or the controller has stopped the clock before, after an error */
		card.told = 0;
		if (done || (c == 24 && !card.missed)) { /* one block, and it is done. If that never came the card waits for it */
			card.state = 4;
			card.deaf = card.wrote = 0;
			if (c == 24)
				until += 96 * 500;
		}
		return took_all;
	}
	sd[STAT] = err;
	return 200;
}

static void go_on(void)
{
	if (dead && t >= away[0]) {
		uint32_t some = card.state == 6 || t < puts_away ? (uint32_t)rand() % 128 : 0;
		for (uint32_t i = card.lba - (some < card.lba - opened ? some : card.lba - opened); i < card.lba; i++)
			store[i % KEPT][rand() % 512] ^= 1;
		card.state = card.app = card.wide = card.fast = card.unsure = card.deaf = card.wrote = card.missed = 0;
		card.sectors = dead;
		card.flaw = dead = 0;
		card.forgot = 1;
	}
	if ((sd[GO] & 0x80) && !running) {
		CHECK(card.state > 1 || (clk & 0x40) || card.forgot, "found at a slow clock");
		CHECK((sd[GO] >> 16 & 0xff) == (card.state < 3 ? 0xaf : card.fast ? 0x58 : 0x68) || card.state < 4 || card.unsure || !card.in || !(sd[GO] & 7),
			"taken over when its data are there");
		int data = (sd[GO] & 15) >= 4 && (sd[GO] & 15) < 8;
		CHECK(!(clk & 0x300) || data, "a command by a clock that may change");
		ran_at = khz();
		if (data)
			moved_at = ran_at;
		until = t;
		until += (uint64_t)card_says() * 96000 / khz();
		running = 1;
		given = sd[GO];
	}
	CHECK(!running || sd[GO] == given || t >= until, "a command is begun while the last one is still under way");
	given = sd[GO];
	CHECK(!running || khz() == ran_at, "the clock changes while it is used");
	if (running && t >= until) {
		sd[GO] &= ~0x80u;
		running = 0;
	}
}

/* The register at a, or 0 if it is none of the card's: what happens on the chip goes on with that as well */
static uint32_t *card_reg(uint32_t a)
{
	go_on();
	if (!(rmu & 1u << 2)) {
		memset(sd, 0, sizeof(sd));
		running = 0;
		left = 0;
	}
	if (a >= 0xc0160000 && a < 0xc0160040)
		return &sd[(a - 0xc0160000) / 4];
	if (a >= 0xc0070500 && a < 0xc0070520)
		return &dma[(a - 0xc0070500) / 4];
	return a == CMU_BASE + 0x14 ? &clk : 0;
}

#endif
