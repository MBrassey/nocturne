/* Host test of the buttons and the headphone jack, which share one wire: random presses, holds and cables with contacts that
 * bounce, against keys.c, route.c and guard.c. A press has to arrive once and as the right button, Back and Play also as what they
 * are when they are held, and the speaker may be on only with an empty jack after a Play. If the headphones are pulled out while that is
 * down, it was meant for them, and the speaker waits for the next one. And if another page comes while a button is down, no more comes of that
 * than what Back and Play mean after two seconds. Of two buttons at once the first counts, and the second only if it is Play, or comes to Play, and not
 * before 150 ms have passed. SEED=n: other presses, and other resistors. */
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
#include <sys/wait.h>
#include "keys.h"
#include "guard.h"
#include "bt.h"
#include "player.h"

#define BOUNCE 5000 /* us at most, for a button */
#define BUSY 20     /* ms that the player may take between two looks at the buttons */
#define PRESSES 200
#define EMPTY 835.  /* what the wire reads while no button is down and nothing in the jack: measured */
#define PLUGGED 700. /* with headphones: between 640 and 784 */
#define PAIRS 300
#define HARDLY 120 /* ms: from then on the second one may count, as contacts bounce and the player may look 20 ms later; and after.. */
#define SURELY 165 /* ..that it does: SLIP_MS in keys.c */

static uint64_t us;
static uint32_t misc[64], speaker_pins;
int bt_state, bt_away, bt_retry;
uint8_t ringing;
void bt_poll(void) {}
void bt_stop(void) { bt_away = 0; }
static int from_afar; /* pressed by a computer */
int trial_key(void)
{
	int k = from_afar;
	from_afar = 0;
	return k;
}
void sim_told(int k) { (void)k; }
void player_fill(void) {}
uint32_t clock_ms(void) { return (uint32_t)(us / 1000); }

/* The buttons, the first five on the common wire, and the jack. Each of these leads the wire to ground through a resistor of its own, so what several of
 * them let through adds up: two buttons read lower than either alone */
enum { NEXT, PREV, M, VOL, BACK, PLAY, JACK, WIRES };
static const int keys[] = { KEY_NEXT, KEY_PREV, KEY_MENU, KEY_DOWN, KEY_BACK, KEY_PLAY };
static const int bands[] = { 0, 50, 256, 336, 512, 624 }; /* between which values each is read as itself (keys.c) */
static double lets[WIRES];
static uint32_t down[WIRES];

static double reads(const uint32_t *is)
{
	double all = 1 / EMPTY;
	for (int i = 0; i < WIRES; i++)
		all += is[i] ? lets[i] : 0;
	return 1 / all;
}

/* Nobody has measured the resistors. So each seed has others, with which all five can be told apart, with headphones in the jack as well. That of Previous
 * is not near the lower end of its band, which the original system begins at 32 */
static void resistors(void)
{
	lets[JACK] = 1 / PLUGGED - 1 / EMPTY;
	for (int i = 0; i < PLAY; i++) {
		int from = i == PREV ? 75 : bands[i] + 5, to = i == NEXT ? 30 : bands[i + 1] - 5;
		do
			lets[i] = 1. / (from + rand() % (to - from)) - 1 / EMPTY;
		while (1 / (1 / EMPTY + lets[i] + lets[JACK]) < bands[i] + 4);
	}
}

/* what is going to happen */
static struct step { uint64_t at; int what; uint32_t v; } plan[60000];
static int nplan, iplan;

volatile uint32_t *sim_reg(uint32_t a)
{
	static uint32_t v;
	for (us++; iplan < nplan && plan[iplan].at <= us; iplan++)
		down[plan[iplan].what] = plan[iplan].v;
	v = a == 0xc0010064 ? (uint32_t)reads(down) + (uint32_t)(rand() % 5) - 2 : a == 0xc001002c ? down[PLAY] * 2 : 0xffffffff;
	return a == 0xc0010064 || a == 0xc001002c || a == 0xc01c0234 ? &v : a == 0xc01c0200 ? &speaker_pins : &misc[a / 4 % 64];
}

void delay(uint32_t n)
{
	while (n--) {
		guard_look();
		us += 585;
	}
}

/* from a to b, with a contact that bounces; when that is over */
static uint64_t change(uint64_t t, int what, uint32_t a, uint32_t b, int max)
{
	for (uint64_t end = t + (uint64_t)(rand() % max);; t += 30 + (uint64_t)(rand() % 400)) {
		plan[nplan].at = t;
		plan[nplan].what = what;
		plan[nplan++].v = t < end && rand() % 2 ? a : b;
		if (t >= end)
			return t;
	}
}

static int fail(int seed, const char *what, int key, int instead)
{
	printf("FAIL %d, at %.1f ms: %s (%d, %d)\n", seed, (double)us / 1000, what, key, instead);
	return 1;
}

static int run(int seed)
{
	static int pressed[2 * PRESSES];
	static uint8_t pulls[2 * PRESSES];
	static uint64_t pages[PRESSES]; /* when another one comes.. */
	static int under[PRESSES];      /* ..and which press it finds: the number in the list, or -1 */
	uint64_t t = 1000000, wrong = 0, moved = 0, begins = 0;
	int n = 0, got = 0, silent = 0, phones = rand() % 2, hold = rand() % 2, npages = 0, ipages = 0;
	resistors();
	down[JACK] = (uint32_t)phones; /* and from then on as the plan has it */
	if (rand() % 3 == 0) { /* Play has switched the player on, and is let go now: that is no press */
		down[PLAY] = 1;
		change(100000 + (uint64_t)(rand() % 4000) * 1000, PLAY, 1, 0, BOUNCE);
		t = 5000000;
	}
	for (int i = 0; i < PRESSES; i++) {
		t += 150000 + BUSY * 1000 + (uint64_t)(rand() % 900000);
		if (rand() % 6 == 0) {
			t = change(t, JACK, (uint32_t)phones, (uint32_t)!phones, 20000) + 100000;
			phones = !phones;
			continue;
		}
		int k = rand() % JACK, secs = k < BACK || rand() % 3 ? 0 : 1 + rand() % 2, other = rand() % 5 == 0, now = k == PLAY && secs && hold && !other;
		if (now)
			pressed[n++] = KEY_NOW;
		if (secs == 2)
			pressed[n++] = k == PLAY ? KEY_LONG : KEY_POWER;
		else if (!now && !(other && k >= BACK))
			pressed[n++] = keys[k];
		t = change(t, k, 0, 1, BOUNCE);
		if (other) {
			pages[npages] = t + (uint64_t)(rand() % 40) * 1000;
			under[npages++] = k >= BACK ? -1 : n - 1;
		}
		t += (uint64_t)(60 + BUSY + rand() % 300 + (k < BACK && other ? 1500 : secs * 1050)) * 1000;
		if (k == PLAY && !secs && !other && phones && rand() % 3) {
			t = change(t, JACK, 1, 0, 20000) + (uint64_t)(rand() % 300) * 1000;
			phones = 0;
			pulls[n - 1] = 1;
		}
		t = change(t, k, 1, 0, BOUNCE);
	}
	keys_init();
	guard_init();
	while (us < t + 500000) {
		guard_poll();
		guard_take_event();
		if (ipages < npages && us >= pages[ipages]) {
			got += under[ipages++] == got; /* down, and not told yet */
			keys_anew();
		}
		keys_hold = (uint8_t)hold; /* it is valid for one look */
		int k = keys_poll();
		if (k) {
			if (got == n || pressed[got] != k)
				return fail(seed, "another button than the one pressed", k, got < n ? pressed[got] : 0);
			got++;
			if (k == KEY_PLAY)
				begins = us + (uint64_t)(rand() % 100000); /* a list may have to be read first */
			us += (uint64_t)(BUSY / 2 + rand() % (BUSY + 1)) * 1000; /* drawing */
		}
		if (begins && us >= begins) {
			begins = 0;
			guard_user_play();
			silent = pulls[got - 1];
			if (!down[JACK] && !silent && us - moved > 500000 && !(speaker_pins >> 23 & 1))
				return fail(seed, "Play, and the speaker is not on", 0, 0);
		}
		if (silent && speaker_pins >> 23 & 1)
			return fail(seed, "the speaker is on, but the headphones were pulled out while Play was down", 0, 0);
		if (down[JACK])
			moved = us;
		if (!(speaker_pins >> 23 & 1) || !down[JACK])
			wrong = us;
		else if (us - wrong > 80000 + BUSY * 1000)
			return fail(seed, "the speaker is on with headphones plugged in", 0, 0);
		delay(1);
		us += (uint64_t)(rand() % 100);
	}
	return got == n ? 0 : fail(seed, "presses are missing", got, n);
}

static int sooner(const void *a, const void *b)
{
	const struct step *x = a, *y = b;
	return (x->at > y->at) - (x->at < y->at);
}

/* Something is drawn, or a storage is read: nobody asks for a button. But wdt_feed() comes every 20 ms at least, and looks at the wires */
static void busy(int ms)
{
	for (uint64_t end = us + (uint64_t)ms * 1000; us < end;) {
		uint64_t step = 1000 + (uint64_t)(rand() % 18000);
		us = us + step < end ? us + step : end;
		guard_look();
	}
}

/* Plays what is planned, and until half a second later. What was told is in told[], and so many of it. The player is busy for most ms at most after each, and
 * from busy_from to busy_to; and at afar_at comes a button that nobody has pressed here: from a computer, or one that the player had put aside (if < 0) */
static int told[40], most, afar;
static uint64_t busy_from, busy_to, afar_at;
static int hear(uint64_t end, int hold)
{
	int n = 0;
	qsort(plan, (size_t)nplan, sizeof(*plan), sooner);
	iplan = 0;
	while (us < end + 500000) {
		if (us >= busy_from && us < busy_to)
			busy((int)((busy_to - us) / 1000) + 1);
		if (afar && us >= afar_at) {
			if (afar < 0)
				key_inject = (uint32_t)-afar;
			else
				from_afar = afar;
			afar = 0;
		}
		guard_poll();
		guard_take_event();
		keys_hold = (uint8_t)hold;
		int k = keys_poll();
		if (k && n < 40)
			told[n++] = k;
		if (k && getenv("TRACE"))
			printf("  %.1f ms: %d told, wire %.0f, Play %u\n", (double)us / 1000, k, reads(down), down[PLAY]);
		if (k)
			busy(BUSY / 2 + rand() % (most - BUSY / 2));
		delay(1);
		us += (uint64_t)(rand() % 100);
	}
	nplan = 0;
	busy_from = busy_to = 0;
	return n;
}

/* which one the keys on the wire would take that for */
static int band(double v)
{
	for (int i = 0; i < PLAY; i++)
		if (v < bands[i + 1])
			return keys[i];
	return 0;
}

/* Two at once, in any order down and up, and with any time between them; but together for 25 ms at least, as the look comes every 20. By one thumb on the edge
 * between them: the first is told, once, and the other one not at all. VOL and Play would go down to "Delete it" and say yes to that. By another thumb, 150 ms
 * later: both, in that order, if one of them is Play; but after Back, Play never counts. If two on the common wire come almost at the same time, nobody knows
 * which was the first: then it is one of them, or what both read as together. That is a third one for M and VOL, or for one of these with Back. But never Back
 * or Next. */
static int pairs(int seed)
{
	resistors();
	keys_init();
	guard_init();
	keys_seek = rand() % 2;
	for (int i = 0; i < PAIRS; i++) {
		int a = rand() % JACK, b = (a + 1 + rand() % PLAY) % JACK, ahead = rand() % 2 ? 50 + rand() % 180 : rand() % 50, first = rand() % 2;
		int two = ahead > SURELY && (a == PLAY || b == PLAY) && a != BACK, perhaps = !two && ahead > HARDLY && (a == PLAY || b == PLAY) && a != BACK;
		uint64_t t = us + 100000, both = t + (uint64_t)ahead * 1000, last = both + 80000 + (uint64_t)(rand() % 120000); /* in all not long enough to scroll */
		uint64_t sooner_up = last - (uint64_t)(rand() % 2 * (rand() % 50) * 1000);
		change(t, a, 0, 1, BOUNCE);
		change(both, b, 0, 1, BOUNCE);
		uint64_t up_a = change(first ? sooner_up : last, a, 1, 0, BOUNCE), up_b = change(first ? last : sooner_up, b, 1, 0, BOUNCE);
		uint32_t is[WIRES] = { [JACK] = down[JACK] };
		is[a] = is[b] = 1;
		double v = reads(is);
		most = two || perhaps || rand() % 4 ? 3 * BUSY / 2 : 200; /* or the second one may come and go before anybody asks */
		int n = hear(up_a > up_b ? up_a : up_b, 0), wire = a < PLAY && b < PLAY, third = wire && (told[0] == band(v - 3) || told[0] == band(v + 3));
		if (third && a != NEXT && b != NEXT && (told[0] == KEY_BACK || told[0] == KEY_NEXT))
			return fail(seed, "two at once read as Back, or as Next", told[0], keys[a]);
		int one = n == 1 && (told[0] == keys[a] || (ahead < 15 && (told[0] == keys[b] || third)));
		if (!(!two && one) && !((two || perhaps) && n == 2 && told[0] == keys[a] && told[1] == keys[b])) {
			printf("the buttons %d and %d, %d ms later: %d told\n", keys[a], keys[b], ahead, n);
			return fail(seed, two ? "two presses are not both told, in their order" : "two at once are not one press", n ? told[0] : 0, keys[a]);
		}
		if (rand() % 8 == 0) {
			down[JACK] = !down[JACK];
			us += 300000;
		}
	}
	return 0;
}

/* What is not by chance: {button, when it goes down, and up, in ms}, up to three of them; hold, seek: as keys_hold and keys_seek; busy: from when to when the
 * player has no time; far: {a button that is pressed from afar, or -1 times one that was put aside, when}. And what has to be told */
static int scenes(int seed)
{
	static const struct { const char *name; int press[3][3], tell[4], hold, seek, busy[2], far[2]; } all[] = {
		{ "Back held, and M for a moment: the menu for switching off comes", { { BACK, 0, 2600 }, { M, 500, 800 } }, { KEY_POWER }, .hold = 0 },
		{ "Back held, and Play for a moment", { { BACK, 0, 2600 }, { PLAY, 500, 800 } }, { KEY_POWER }, .hold = 0 },
		{ "Back held has done its work, so Play counts", { { BACK, 0, 2900 }, { PLAY, 2400, 2600 } }, { KEY_POWER, KEY_PLAY }, .hold = 0 },
		{ "Play for a moment, and Back held with it", { { PLAY, 0, 400 }, { BACK, 60, 2800 } }, { KEY_PLAY, KEY_POWER }, .hold = 0 },
		{ "Play for a moment, and Back held after it", { { PLAY, 0, 400 }, { BACK, 200, 2800 } }, { KEY_PLAY, KEY_POWER }, .hold = 0 },
		{ "both held, in a pocket: one press of Play, and the power menu", { { PLAY, 0, 2800 }, { BACK, 300, 2900 } }, { KEY_PLAY, KEY_POWER }, .hold = 0 },
		{ "the same, and both went down together", { { PLAY, 0, 2800 }, { BACK, 50, 2900 } }, { KEY_LONG, KEY_POWER }, .hold = 0 },
		{ "Play held, and the thumb is on VOL, too", { { PLAY, 0, 1200 }, { VOL, 80, 400 } }, { KEY_NOW }, .hold = 1 },
		{ "Play held has done its work: what comes now counts", { { PLAY, 0, 1600 }, { VOL, 1000, 1200 } }, { KEY_NOW, KEY_DOWN }, .hold = 1 },
		{ "Play let go while VOL is still down: that is not waited for", { { PLAY, 0, 300 }, { VOL, 100, 3000 } }, { KEY_PLAY }, .hold = 0 },
		{ "VOL held goes on, whatever Play does", { { VOL, 0, 520 }, { PLAY, 200, 300 } }, { KEY_DOWN, KEY_PLAY, KEY_DOWN }, .hold = 0 },
		{ "VOL, and then Play", { { VOL, 0, 120 }, { PLAY, 150, 300 } }, { KEY_DOWN, KEY_PLAY }, .hold = 0 },
		{ "Play, and then VOL", { { PLAY, 0, 120 }, { VOL, 150, 300 } }, { KEY_PLAY, KEY_DOWN }, .hold = 0 },
		{ "Back, and then Play", { { BACK, 0, 120 }, { PLAY, 150, 300 } }, { KEY_BACK, KEY_PLAY }, .hold = 0 },
		{ "two thumbs: VOL, and Play before that is up", { { VOL, 0, 230 }, { PLAY, 190, 320 } }, { KEY_DOWN, KEY_PLAY }, .hold = 0 },
		{ "two thumbs: Play, and VOL before that is up", { { PLAY, 0, 230 }, { VOL, 190, 320 } }, { KEY_PLAY, KEY_DOWN }, .hold = 0 },
		{ "two thumbs: Next, which waits for its release, and Play", { { NEXT, 0, 400 }, { PLAY, 190, 320 } }, { KEY_NEXT, KEY_PLAY }, .seek = 1 },
		{ "three at once, as in a pocket", { { VOL, 0, 300 }, { PLAY, 100, 400 }, { BACK, 150, 3500 } }, { KEY_DOWN }, .hold = 0 },
		{ "Play let go while something is drawn, and then VOL", { { PLAY, 0, 120 }, { VOL, 180, 300 } }, { KEY_PLAY, KEY_DOWN }, .busy = { 100, 250 } },
		{ "the same, but VOL came to it", { { PLAY, 0, 120 }, { VOL, 90, 300 } }, { KEY_PLAY }, .busy = { 60, 250 } },
		{ "VOL goes and Play has come while the line is drawn", { { VOL, 0, 100 }, { PLAY, 40, 200 } }, { KEY_DOWN }, .busy = { 20, 150 } },
		{ "both come and VOL goes while something is drawn", { { VOL, 0, 100 }, { PLAY, 40, 260 } }, { KEY_PLAY }, .busy = { -10, 150 } },
		{ "both come and Play goes while something is drawn", { { PLAY, 0, 100 }, { VOL, 40, 260 } }, { KEY_DOWN }, .busy = { -10, 150 } },
		{ "VOL goes down while something is drawn, and Play later", { { VOL, 0, 320 }, { PLAY, 200, 420 } }, { KEY_DOWN, KEY_PLAY }, .busy = { -10, 120 } },
		{ "Play goes down while something is drawn, and VOL later", { { PLAY, 0, 320 }, { VOL, 200, 420 } }, { KEY_PLAY, KEY_DOWN }, .busy = { -10, 120 } },
		{ "Play is down, and another one comes from afar", { { PLAY, 0, 300 } }, { KEY_PLAY, KEY_NEXT }, .far = { KEY_NEXT, 100 } },
		{ "the same while something is drawn", { { PLAY, 0, 200 } }, { KEY_PLAY, KEY_NEXT }, .busy = { 100, 400 }, .far = { KEY_NEXT, 300 } },
		{ "Play is down, and the player closes a page by itself", { { PLAY, 0, 300 } }, { KEY_BACK, KEY_PLAY }, .far = { -KEY_BACK, 100 } },
		{ "Play held for long, and another one from afar", { { PLAY, 0, 6700 } }, { KEY_LONG, KEY_DOWN }, .far = { KEY_DOWN, 500 } },
		{ "one from afar, then Play, while something is drawn", { { PLAY, 200, 500 } }, { KEY_NEXT, KEY_PLAY }, .busy = { 50, 300 }, .far = { KEY_NEXT, 50 } },
	};
	resistors();
	keys_init();
	guard_init();
	down[JACK] = (uint32_t)(seed & 1);
	most = 3 * BUSY / 2;
	for (unsigned i = 0; i < sizeof(all) / sizeof(*all); i++) {
		uint64_t t = us + 200000, end = t;
		for (int k = 0; k < 3; k++) {
			const int *press = all[i].press[k];
			if (!press[2])
				continue;
			change(t + (uint64_t)press[1] * 1000, press[0], 0, 1, BOUNCE);
			uint64_t up = change(t + (uint64_t)press[2] * 1000, press[0], 1, 0, BOUNCE);
			end = up > end ? up : end;
		}
		busy_from = t + (uint64_t)(all[i].busy[0] * 1000);
		busy_to = t + (uint64_t)all[i].busy[1] * 1000;
		afar = all[i].far[0];
		afar_at = t + (uint64_t)all[i].far[1] * 1000;
		keys_seek = all[i].seek;
		int n = hear(end, all[i].hold), wanted = 0;
		while (wanted < 4 && all[i].tell[wanted])
			wanted++;
		for (int k = 0; k < n || k < wanted; k++)
			if (k >= n || k >= wanted || told[k] != all[i].tell[k]) {
				printf("%s\n", all[i].name);
				return fail(seed, "another button than the one that counts", k < n ? told[k] : 0, k < wanted ? all[i].tell[k] : 0);
			}
	}
	return 0;
}

int main(void)
{
	const char *one = getenv("TRACE"), *from = getenv("SEED"); /* TRACE=n: that one alone, and what is told */
	int bad = 0, first = one ? atoi(one) : from ? atoi(from) * 200 : 0;
	for (int seed = first; seed < first + (one ? 1 : 180); seed++) { /* each in a process of its own: with fresh variables */
		int st = 1;
		fflush(stdout);
		pid_t p = fork();
		if (!p) {
			srand((unsigned)seed);
			int r = seed % 3 == 0 ? run(seed) : seed % 3 == 1 ? pairs(seed) : scenes(seed);
			fflush(stdout);
			_exit(r);
		}
		waitpid(p, &st, 0);
		bad += st != 0;
	}
	printf(bad ? "wire_test: %d FAILED\n" : "wire_test: all passed\n", bad);
	return bad != 0;
}
