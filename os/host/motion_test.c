/* Host test of the two wires (wires.c) with both chips on them, the radio's and the motion sensor, bit by bit; and of the step
 * counter (steps.c) that looks at the sensor while the radio is in use. */
#include <math.h>
#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>
#include "../src/stepsapp.c"
#include "radio.h"
#include "tapes.h"
#include "audio.h"
#include "adc.h"

enum { SCL = 24, SDA = 25 };
static int fails;
#define CHECK(c, ...) do { if (!(c)) { printf("FAIL %s:%d ", __FILE__, __LINE__); printf(__VA_ARGS__); puts(""); fails++; } } while (0)

static uint64_t t = 96000000; /* turns of the processor */
uint32_t clock_ms(void) { return (uint32_t)(t / 96000); }
void sim_must(int ok, const char *what) { CHECK(ok, "%s", what); }

/* ---------- the chips, and the wires: a line is up unless somebody pulls it down ---------- */

enum { IDLE, ADDRESSED, TAKING, GIVING };
static struct chip {
	int address, gone, phase, bits, byte, n;
	int pull;      /* it holds the data wire down */
	int by_number; /* the first byte written says which register: the sensor. The radio's chip begins at the same ones always */
	int at;        /* the register whose turn it is */
	int writes, reads, strange; /* transfers; bytes written where nothing is to be written */
	uint8_t reg[256], got[32];
} tuner = { .address = 0x20 }, motion = { .address = SENSOR, .by_number = 1 };
static struct chip *const chips[] = { &tuner, &motion };

static uint32_t out, in, pad[64], other;
static int scl = 1, sda = 1, stuck_scl, stuck_sda, fight, chip_wins;
static uint64_t fell, rose, stopped;
static struct { uint64_t low, high, before, between; } least;
static uint64_t cut; /* the player starts anew at this moment */
static jmp_buf anew;

static void keep(struct chip *c)
{
	uint8_t v = (uint8_t)c->byte;
	if (!c->by_number) {
		c->got[c->n % 32] = v;
	} else if (!c->n) {
		c->at = v;
	} else {
		c->strange += c->at < 0x0f || c->at > 0x11;
		c->reg[c->at++ & 255] = v;
	}
	c->n++;
}

/* The clock has come down: now a chip may change the data wire. */
static void falls(struct chip *c)
{
	int mine = (c->byte & 0xfe) == c->address && !c->gone;
	if (c->bits == 8) {
		c->pull = c->phase == TAKING || (c->phase == ADDRESSED && mine);
		if (c->phase == TAKING)
			keep(c);
	} else if (c->bits == 9) {
		c->bits = c->pull = 0;
		if (c->phase == GIVING) {
			c->at++;
		} else if (c->phase == ADDRESSED) {
			c->phase = !mine ? IDLE : c->byte & 1 ? GIVING : TAKING;
			c->n = 0;
			if (!c->by_number)
				c->at = 0;
		}
	}
	if (c->phase == GIVING && c->bits < 8)
		c->pull = !(c->reg[c->at & 255] >> (7 - c->bits) & 1);
}

/* It has gone up: a bit counts. */
static void rises(struct chip *c)
{
	if (c->phase != GIVING && c->bits < 8)
		c->byte = (c->byte << 1 | sda) & 0xff;
	if (c->phase == GIVING && c->bits == 8 && sda) { /* that was enough */
		c->phase = IDLE;
		c->reads++;
	}
	c->bits++;
}

static int data(void)
{
	int drives = (pad[SDA] & 0x40) != 0, up = (int)(out >> SDA & 1), pull = tuner.pull || motion.pull;
	fight += drives && up && pull && scl;
	return !stuck_sda && (drives ? up && !(pull && chip_wins) : !pull);
}

static void shorter(uint64_t *least, uint64_t since) { *least = t - since < *least ? t - since : *least; }

static void lines(void)
{
	int clock = stuck_scl ? 0 : pad[SCL] & 0x40 ? out >> SCL & 1 : 1, d = data();
	if (clock && scl && d != sda) { /* start and stop: the data wire moves while the clock is up */
		if (d) {
			stopped = t;
		} else {
			shorter(&least.before, rose);
			shorter(&least.between, stopped);
		}
		for (int i = 0; i < 2; i++) {
			chips[i]->writes += d && chips[i]->phase == TAKING;
			chips[i]->phase = d ? IDLE : ADDRESSED;
			chips[i]->bits = chips[i]->pull = 0;
		}
	}
	sda = d;
	if (clock != scl) {
		shorter(clock ? &least.low : &least.high, clock ? fell : rose);
		*(clock ? &rose : &fell) = t;
		scl = clock;
		for (int i = 0; i < 2; i++)
			if (chips[i]->phase != IDLE)
				clock ? rises(chips[i]) : falls(chips[i]);
		sda = data();
	}
}

uint32_t cycles(void)
{
	lines();
	t += 30;
	if (cut && t >= cut) {
		cut = 0;
		longjmp(anew, 1);
	}
	return (uint32_t)t;
}

volatile uint32_t *sim_reg(uint32_t a)
{
	static uint32_t date;
	date = 26 << 16 | 12 << 8 | 30;
	lines();
	t += 10;
	in = (uint32_t)sda << SDA | (uint32_t)scl << SCL;
	return a == 0xc01c0200 ? &out : a == 0xc01c0230 ? &in : a >= 0xc01c0004 && a < 0xc01c0104 ? &pad[(a - 0xc01c0004) / 4] : a == CLOCK_DATE ? &date : &other;
}

/* ---------- the rest of the player, as far as it matters here ---------- */

struct settings set;
int player_bell;
char tape_news[24];
uint8_t shared_buf[SHARED_BUF];
void player_fill(void) { }
int clock_now(void) { return 0; }
const char *own_file(const char *name) { (void)name; return 0; }
uint32_t sum_until(const void *from, unsigned n) { (void)from; return n; }

/* ---------- transfers ---------- */

static int dice(int n)
{
	static uint32_t seed = 1;
	seed = seed * 1664525u + 1013904223u;
	return (int)((seed >> 8) % (uint32_t)n);
}

static int idle(void)
{
	lines();
	return scl && sda && tuner.phase == IDLE && motion.phase == IDLE && !tuner.pull && !motion.pull;
}

/* One use of a chip, with random contents. Did the right one get the right thing, and the other one nothing? */
static int once(int which)
{
	uint8_t b[12], to[2] = { (uint8_t)(0x0f + dice(3)), (uint8_t)dice(256) }, at = (uint8_t)dice(120);
	int n = 1 + dice(12), ok, had[4] = { tuner.writes, tuner.reads, motion.writes, motion.reads };
	for (int i = 0; i < 12; i++) {
		b[i] = (uint8_t)dice(256);
		tuner.reg[i] = (uint8_t)dice(256);
		if (which == 2)
			motion.reg[at + i] = (uint8_t)dice(256);
	}
	if (which == 0)
		ok = chip_write(b, n) && !memcmp(tuner.got, b, (size_t)n) && tuner.n == n;
	else if (which == 1)
		ok = chip_read(b, n) && !memcmp(tuner.reg, b, (size_t)n);
	else if (which == 2)
		ok = wires(SENSOR, &at, 1, b, n) && !memcmp(motion.reg + at, b, (size_t)n);
	else
		ok = wires(SENSOR, to, 2, 0, 0) && motion.reg[to[0]] == to[1];
	had[which == 3 ? 2 : which == 2 ? 3 : which]++;
	return ok && idle() && had[0] == tuner.writes && had[1] == tuner.reads && had[2] == motion.writes && had[3] == motion.reads;
}

static void both(void)
{
	int bad = 0, n = 20000;
	least.low = least.high = least.before = least.between = 1u << 30;
	for (int i = 0; i < n; i++)
		bad += !once(dice(4));
	CHECK(!bad, "%d of %d transfers were wrong", bad, n);
	CHECK(!fight, "both sides drove a wire %d times", fight);
	CHECK(!motion.strange, "%d bytes went to strange registers", motion.strange);
	/* what the sensor's data sheet asks for at 400 kHz */
	CHECK(least.low >= 1.3 * 96 && least.high >= .6 * 96 && least.before >= .6 * 96 && least.between >= 1.3 * 96, "too fast: %.2f %.2f %.2f %.2f us",
		(double)least.low / 96, (double)least.high / 96, (double)least.before / 96, (double)least.between / 96);
	printf("ok    %d transfers in any order, radio and sensor; the clock is down for %.1f us and up for %.1f us at least\n", n, (double)least.low / 96, (double)least.high / 96);
}

/* ---------- faults ---------- */

static double lasts(void) /* one look of the counter, in ms */
{
	uint64_t from = t;
	pace.due = pace.next = clock_ms();
	steps_poll();
	return (double)(t - from) / 96000;
}

static int found(void)
{
	pace.there = 0;
	part_in = A_FILE + 1; /* the part that has it */
	sensor();
	return pace.there == AWAKE && motion.reg[0x0f] == 0x42 && motion.reg[0x10] == 0x06 && motion.reg[0x11] == 0x1c;
}

static void faults(void)
{
	double ms[4];
	motion.reg[1] = ID;
	CHECK(found(), "the sensor is not found");
	ms[0] = lasts();
	motion.gone = 1;
	ms[1] = lasts();
	CHECK(!found() && !pace.there && idle(), "it is not there, but answers");
	motion.gone = 0;
	pace.there = AWAKE;
	stuck_sda = 1;
	ms[2] = lasts();
	CHECK(!found(), "it answers over a wire that is held down");
	stuck_sda = 0;
	CHECK(found(), "not found after the data wire was held down");
	stuck_scl = 1;
	ms[3] = lasts();
	CHECK(!found(), "it answers without a clock");
	stuck_scl = 0;
	CHECK(found(), "not found after the clock's wire was held down");
	CHECK(ms[0] < .8 && ms[1] < .8 && ms[2] < .8 && ms[3] < .8, "that takes long: %.2f %.2f %.2f %.2f ms", ms[0], ms[1], ms[2], ms[3]);
	printf("ok    one look takes %.2f ms; %.2f without a sensor, %.2f and %.2f with a wire held down\n", ms[0], ms[1], ms[2], ms[3]);
}

/* The player starts anew in the middle of a transfer, at any moment of it: a chip still waits for the rest, and may hold the wire. The radio's
 * chip has to hear all the same that it is to switch off, and the sensor has to be found. Nothing of what goes over the wires meanwhile may be
 * taken for a byte that is to be kept. */
static void restarts(void)
{
	int lost = 0, deaf = 0, wrong = 0, n = 0;
	motion.strange = 0;
	for (chip_wins = 0; chip_wins < 2; chip_wins++)
		for (int which = 0; which < 4; which++)
			for (int at = 100, more = 1; more; at += 97, n++) {
				uint8_t b[12] = { which == 3 ? 0x11 : 2, 0x1c };
				memset(motion.reg, dice(3) ? 0 : dice(256), 256); /* zeros hold the wire down for long */
				memset(tuner.reg, 0, 256);
				cut = t + (uint64_t)at;
				if (!setjmp(anew)) {
					if (which == 0)
						chip_write(b, 12);
					else if (which == 1)
						chip_read(b, 12);
					else
						wires(SENSOR, b, which - 1, b + 2, which == 2 ? 6 : 0);
					cut = 0;
					more = 0;
				}
				motion.reg[1] = ID;
				pad[SCL] = pad[SDA] = 0; /* nobody drives */
				lines();
				t += 9600000;
				int told = tuner.n + (tuner.bits == 8), taking = tuner.phase == TAKING;
				wires_free();
				wrong += taking && tuner.n > told;
				tuner.n = 0;
				chip_off_start();
				deaf += tuner.n != 2 || tuner.got[0] || tuner.got[1];
				lost += !found();
			}
	chip_wins = 0;
	CHECK(!deaf, "after %d of %d restarts in the middle of a transfer the radio's chip was not switched off", deaf, n);
	CHECK(!lost, "after %d of %d restarts in the middle of a transfer the sensor was not found", lost, n);
	CHECK(!wrong && !motion.strange, "%d and %d bytes were taken that nobody sent", wrong, motion.strange);
	printf("ok    %d restarts in the middle of a transfer: the radio's chip was switched off and the sensor found every time, and nothing wrong was written\n", n);
}

/* ---------- somebody walks, and the radio is tuned and asked what it hears all the time ---------- */

static void walking(void)
{
	int bad = 0, asked = 0, looks;
	uint64_t from = t, used = 0;
	memset(&steps, 0, sizeof(steps));
	memset(&pace, 0, sizeof(pace));
	steps.wish.goal = 1u << 30;
	CHECK(found(), "the sensor is not found");
	looks = motion.reads;
	while (t - from < 300ull * 96000000) {
		double turn = (double)(t - from) / 96e6 * 110 / 60 * 2 * M_PI, up = 1 + .27 * (cos(turn) + .35 * cos(2 * turn + 1)), g[3] = { .12 * up, -.35 * up, .93 * up };
		for (int i = 0; i < 3; i++) {
			int v = (int)(g[i] * 4096) & ~3;
			motion.reg[2 + 2 * i] = (uint8_t)v;
			motion.reg[3 + 2 * i] = (uint8_t)(v >> 8);
		}
		uint64_t before = t;
		steps_poll();
		used += t - before;
		if (!dice(8)) {
			bad += !once(dice(2));
			asked++;
		}
		t += 96000;
	}
	int n = (int)(steps.today.steps >> 8);
	looks = motion.reads - looks;
	CHECK(!bad, "%d of the radio's %d transfers were wrong", bad, asked);
	CHECK(n > 543 && n < 555, "%d steps instead of 550", n);
	CHECK(looks >= 7490 && looks <= 7510, "%d looks in 300 seconds", looks);
	printf("ok    550 steps, and the radio in use (%d transfers): %d counted, %.1f looks a second, which take %.1f %% of the time\n", asked, n, looks / 300., (double)used / 3e9 / 96 * 1000);
}

int main(void)
{
	both();
	faults();
	restarts();
	walking();
	return fails != 0;
}
