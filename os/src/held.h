/* How the player is held, for a liquid in it (chargeapp.c, liquidapp.c): where down is, and what pulls. Asks the motion sensor itself, each time that held() is
 * called; that is every 32 ms or so. How it works, and how to find out which way the sensor points: docs/dev/liquid.md.
 * Who includes it has root() and sine(), as in neon.h. */
#ifndef A02_HELD_H
#define A02_HELD_H
#include "steps.h"
#include "tilt.h"
#include "wires.h"

#define ONE_G 4096             /* the sensor's */
#define LEAST (ONE_G / 7)      /* so much pulls at least: when the player lies on its back, too */
#define STRAIGHT (ONE_G / 14)  /* four degrees: one that is held nearly straight has a level surface */
#define TREMBLES (ONE_G / 14)  /* what changes by less is only the sensor's own noise.. */
#define SHAKEN 3               /* ..and the rest counts so many times as much */
#define HARDEST (5 * ONE_G)

#ifndef HELD_RAW
#define HELD_RAW static
#endif
#ifndef HELD_BY /* who holds it if the sensor says nothing: what that would feel then */
#define HELD_BY(now, x, y) (void)0
#endif
HELD_RAW int16_t liquid_raw[3] __attribute__((aligned(4))); /* what the sensor said last, in its own order (tilt.h) */
static struct { int x, y; } slow, low, pull; /* how it is held, evened out; which way down is, 256 long; and what moves the liquid */
static int calm[3];            /* the same for all three directions, over a second */
static uint8_t woken, by_itself; /* the sensor was asleep; nothing comes from it */
static uint32_t heard, moved;  /* since then nothing has come from it; and nobody has moved the player */
static int heaves;             /* a larger wave: so many times are left of it */

static int within(int v, int most) { return v > most ? most : v < -most ? -most : v; }

static void held_begin(uint32_t now)
{
	static const uint8_t on[][2] = { { 0x0f, 0x42 }, { 0x10, 0x06 }, { 0x11, 0x1c } }; /* as in stepsapp.c: nothing else may ever be written */
	uint8_t id = 0;
	heard = moved = now;
	low.y = 256;
	slow.y = ONE_G;
	if (pace.there == AWAKE)
		return;
	for (int i = 0; i < 3 && id != 0x13; i++)
		wires(SENSOR, (const uint8_t *)"\1", 1, &id, 1);
	for (int i = 0; i < 3 && id == 0x13; i++)
		woken = (uint8_t)wires(SENSOR, on[i], 2, 0, 0);
}

static void held_end(void)
{
	if (woken)
		wires(SENSOR, (const uint8_t *)"\x11\x9e", 2, 0, 0);
}

/* settled: what is felt from now on counts as a movement; not when the page has just come, and nothing is known yet */
static void held(uint32_t now, int settled)
{
	int16_t raw[4] = { 0 };
	int x = 0, y = ONE_G, length = 0, change = 0;
	if (wires(SENSOR, (const uint8_t *)"\2", 1, (uint8_t *)raw, 6))
		for (int i = 0; i < 3; i++) {
			liquid_raw[i] = raw[i];
			length += abs(raw[i]);
			change += abs(raw[i] - calm[i]);
			calm[i] += (raw[i] - calm[i]) / 32;
		}
	if (length > ONE_G / 3) /* nobody falls for a second: such a sensor is none */
		heard = now;
	by_itself = now - heard > 1000;
	if (!by_itself) {
		x = tilt(liquid_raw, 0);
		y = tilt(liquid_raw, 1);
		if (change > ONE_G / 7 && settled)
			moved = now;
	} else {
		HELD_BY(now, &x, &y);
	}
	/* a small change counts slowly, a larger one soon, and more than it is */
	x = within(x - slow.x, HARDEST);
	y = within(y - slow.y, HARDEST);
	int quick = root(x * x + y * y), more = quick > TREMBLES ? (quick - TREMBLES) * SHAKEN * 256 / quick : 0, soon = more ? 4 : 32;
	pull.x = slow.x - within(slow.x, STRAIGHT);
	pull.y = slow.y - within(slow.y, STRAIGHT);
	slow.x += x / soon;
	slow.y += y / soon;
	int l = root(pull.x * pull.x + pull.y * pull.y);
	pull.y += most(0, LEAST - l); /* it lies flat: then down is where the lower edge is */
	l = root(pull.x * pull.x + pull.y * pull.y);
	if (l > LEAST / 4) {
		low.x += (pull.x * 256 / l - low.x) / 4;
		low.y += (pull.y * 256 / l - low.y) / 4;
	}
	/* it never lies quite still; and now and then a larger wave goes through it */
	int t = (int)(now % 100000), sway = (sine(t * 13) + sine(t * 8 + 9000)) >> (by_itself ? 6 : 8);
	if (heaves)
		sway += sine(--heaves * 2048) / 32;
	pull.x = within(pull.x + (x * more >> 8) + (low.y * sway >> 8), HARDEST);
	pull.y = within(pull.y + (y * more >> 8) - (low.x * sway >> 8), HARDEST);
}
#endif
