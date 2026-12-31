/* Host test of src/route.c: headphones put in and pulled out, bouncing, behind held buttons, with samples taken often and seldom. */
#include <stdio.h>
#include <stdlib.h>
#include "route.h"

#define EMPTY 836
#define EMPTY_PLAYING 811 /* measured while the DAC was running */
#define PHONES 700
#define KEY_BACK 559
#define KEY_NEXT 0

static int fails, step, events;
static uint32_t now;
static struct route r;
#define CHECK(c, msg) do { if (!(c)) { printf("FAIL %s:%d, a sample every %d ms: %s\n", __FILE__, __LINE__, step, msg); fails++; } } while (0)

/* for so long, up to and including the last ms; the last event */
static int feed(uint32_t raw, int ms)
{
	int last = ROUTE_EV_NONE;
	for (uint32_t end = now + (uint32_t)ms; (int32_t)(end - now) > 0;) {
		int e = route_sample(&r, raw, now);
		now += (uint32_t)step;
		if (e != ROUTE_EV_NONE) {
			last = e;
			events++;
		}
	}
	return last;
}

/* the first sample and all but the last that it takes; then that one */
static int nearly(void) { int n = ROUTE_MS / step; return (n < ROUTE_SAMPLES - 1 ? ROUTE_SAMPLES - 1 : n) * step; }
static int one(uint32_t raw) { return feed(raw, 1); }
static int settle(uint32_t raw) { int e = feed(raw, nearly()); return e | one(raw); }
static void anew(void) { route_reset(&r); events = 0; }

static void test_start(void)
{
	anew();
	CHECK(!route_gate(&r) && !route_audible(&r) && !route_arm(&r), "something is on before anything is known");
	feed(EMPTY, nearly());
	CHECK(r.jack == JACK_UNKNOWN && !route_arm(&r), "decided too early");
	one(EMPTY);
	CHECK(r.jack == JACK_EMPTY && !events, "how it was found is not an event");
	CHECK(!route_gate(&r), "speaker without a Play");
	CHECK(route_arm(&r) && route_gate(&r) && route_audible(&r), "a Play turns the speaker on");
	anew();
	settle(PHONES);
	CHECK(r.jack == JACK_PHONES && !events && route_audible(&r) && !route_gate(&r) && !route_arm(&r), "started with headphones");
}

static void test_put_in(void)
{
	anew();
	settle(EMPTY);
	route_arm(&r);
	CHECK(feed(PHONES, nearly()) == ROUTE_EV_NONE, "decided too early");
	CHECK(one(PHONES) == ROUTE_EV_INSERTED && events == 1 && r.jack == JACK_PHONES, "headphones put in");
	CHECK(route_audible(&r) && !route_gate(&r) && !r.armed, "the speaker goes off");
}

static void test_pulled_out(void)
{
	anew();
	settle(PHONES);
	route_arm(&r); /* counts for nothing with headphones in */
	for (int i = 0; i < 1000; i++) {
		int e = one(EMPTY);
		CHECK(!route_gate(&r), "out loud after the headphones were pulled out");
		CHECK(e != ROUTE_EV_INSERTED, "wrong event");
	}
	CHECK(events == 1 && r.jack == JACK_EMPTY && !route_audible(&r), "pulled out: once");
	CHECK(route_arm(&r) && route_gate(&r), "the next Play may use the speaker");
}

static void test_buttons(void)
{
	anew();
	settle(EMPTY_PLAYING);
	route_arm(&r);
	feed(KEY_BACK, 1500);
	CHECK(route_gate(&r) && r.jack == JACK_EMPTY && !events, "a held button interrupts the speaker");
	CHECK(route_arm(&r) && route_gate(&r), "so does another Play during it");
	feed(PHONES, 3); /* let go: through the range of headphones */
	CHECK(route_gate(&r) && !events, "letting go looks like headphones");
	settle(EMPTY_PLAYING);
	CHECK(route_gate(&r) && !events, "something changed after a button");

	anew();
	settle(EMPTY);
	feed(KEY_NEXT, 50);
	CHECK(!route_arm(&r) && !route_gate(&r), "armed without knowing what is in the jack");
	settle(EMPTY);
	CHECK(route_arm(&r), "not armed after the button");

	feed(KEY_NEXT, 50);
	CHECK(settle(PHONES) == ROUTE_EV_INSERTED && !route_gate(&r) && !r.armed, "put in behind a held button");
	feed(KEY_NEXT, 50);
	CHECK(!route_gate(&r) && !route_arm(&r), "speaker during a button with headphones");
	CHECK(settle(EMPTY) == ROUTE_EV_REMOVED && !route_gate(&r), "pulled out behind a held button");
}

static void test_bounce(void)
{
	anew();
	settle(EMPTY);
	route_arm(&r);
	for (int i = 0; i < 200; i++) {
		one(i & 1 ? EMPTY : PHONES);
		CHECK(route_gate(&r) && !events, "a bouncing contact changes something");
	}
	CHECK(settle(PHONES) == ROUTE_EV_INSERTED && events == 1 && !r.armed, "it settles: once");
	CHECK(settle(EMPTY) == ROUTE_EV_REMOVED && events == 2 && !route_gate(&r), "and out again");
}

/* Anything in any order: what must be true after every sample. */
static void test_random(void)
{
	static const uint32_t some[] = { 0, 140, 279, 420, 559, 630, 639, 640, 700, 783, 784, 811, 836, 900, 1023 };
	for (int trial = 0; trial < 500 && fails < 20; trial++) {
		anew();
		int wanted = 0, jack = JACK_UNKNOWN;
		uint32_t phones = now, empty = now; /* the last sample that was not so */
		for (int i = 0; i < 3000 && fails < 20; i++) {
			uint32_t v = rand() % 4 ? some[rand() % 15] : (uint32_t)rand() % 1024;
			for (int k = rand() % 60; k >= 0; k--) {
				step = 1 + rand() % 12;
				if (v < ROUTE_JACK_THR)
					empty = now;
				if (v < ROUTE_PHONES_MIN || v >= ROUTE_JACK_THR)
					phones = now;
				uint32_t t = now;
				int e = one(v);
				CHECK((e != ROUTE_EV_NONE) == (r.jack != jack && jack != JACK_UNKNOWN), "an event for each change, and only then");
				if (r.jack != jack)
					wanted = 0;
				jack = r.jack;
				CHECK(!route_gate(&r) || (wanted && jack == JACK_EMPTY), "speaker without a Play since the last change");
				CHECK(!route_gate(&r) || t - phones < ROUTE_MS + ROUTE_SAMPLES * 12, "speaker with headphones in");
			}
			if (rand() % 50 == 0) {
				int armed = route_arm(&r);
				CHECK(!armed || wanted || now - empty >= ROUTE_MS, "armed without a good look");
				wanted = armed;
			}
		}
	}
}

int main(void)
{
	static const int steps[] = { 1, 2, 5, 10, 25 };
	now = 0xffffff00; /* the clock runs over, too */
	for (int i = 0; i < 5; i++) {
		step = steps[i];
		test_start();
		test_put_in();
		test_pulled_out();
		test_buttons();
		test_bounce();
	}
	test_random();
	printf(fails ? "route_test: %d FAILED\n" : "route_test: all passed\n", fails);
	return fails != 0;
}
