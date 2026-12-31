/* Host test of the buttons and the headphone jack, which share one wire: random presses, holds and cables with contacts that
 * bounce, against keys.c, route.c and guard.c. A press has to arrive once and as the right button, Back and Play also as what they
 * are when they are held, and the speaker may be on only with an empty jack after a Play. SEED=n: other presses. */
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
#define REST 9999   /* no button is down: as the jack has it */

static uint64_t us;
static uint32_t level = REST, rest = 837, play_flag, misc[64], speaker_pins;
int bt_state, bt_away, bt_retry;
uint8_t ringing;
void bt_poll(void) {}
void bt_stop(void) { bt_away = 0; }
int trial_key(void) { return 0; }
void player_fill(void) {}
uint32_t clock_ms(void) { return (uint32_t)(us / 1000); }

/* what is going to happen */
enum { WIRE, PLAY, JACK };
static struct { uint64_t at; int what; uint32_t v; } plan[60000];
static int nplan, iplan;

volatile uint32_t *sim_reg(uint32_t a)
{
	static uint32_t v;
	for (us++; iplan < nplan && plan[iplan].at <= us; iplan++)
		*(plan[iplan].what == WIRE ? &level : plan[iplan].what == PLAY ? &play_flag : &rest) = plan[iplan].v;
	v = a == 0xc0010064 ? (level == REST ? rest : level) + (uint32_t)(rand() % 5) - 2 : a == 0xc001002c ? play_flag : 0xffffffff;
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
	static const uint32_t levels[2][5] = { { 12, 150, 296, 420, 560 }, { 12, 140, 270, 385, 530 } }; /* without and with headphones */
	static const int keys[] = { KEY_NEXT, KEY_PREV, KEY_MENU, KEY_DOWN, KEY_BACK, KEY_PLAY };
	static int pressed[2 * PRESSES];
	uint64_t t = 1000000, wrong = 0;
	int n = 0, got = 0, phones = rand() % 2, hold = rand() % 2;
	rest = phones ? 700 : 837; /* and from then on as the plan has it */
	if (rand() % 3 == 0) { /* Play has switched the player on, and is let go now: that is no press */
		play_flag = 2;
		change(100000 + (uint64_t)(rand() % 4000) * 1000, PLAY, 2, 0, BOUNCE);
		t = 5000000;
	}
	for (int i = 0; i < PRESSES; i++) {
		t += 150000 + BUSY * 1000 + (uint64_t)(rand() % 900000);
		if (rand() % 6 == 0) {
			t = change(t, JACK, phones ? 700 : 837, phones ? 837 : 700, 20000) + 100000;
			phones = !phones;
			continue;
		}
		int k = rand() % 6, what = k == 5 ? PLAY : WIRE, secs = k < 4 || rand() % 3 ? 0 : 1 + rand() % 2, now = k == 5 && secs && hold;
		uint32_t up = k == 5 ? 0 : REST, down = k == 5 ? 2 : levels[phones][k];
		if (now)
			pressed[n++] = KEY_NOW;
		if (secs == 2)
			pressed[n++] = k == 5 ? KEY_LONG : KEY_POWER;
		else if (!now)
			pressed[n++] = keys[k];
		t = change(t, what, up, down, BOUNCE) + (uint64_t)(60 + BUSY + rand() % 300 + secs * 1050) * 1000;
		t = change(t, what, down, up, BOUNCE);
	}
	keys_init();
	guard_init();
	while (us < t + 500000) {
		guard_poll();
		guard_take_event();
		keys_hold = (uint8_t)hold; /* it is valid for one look */
		int k = keys_poll();
		if (k) {
			if (got == n || pressed[got] != k)
				return fail(seed, "another button than the one pressed", k, got < n ? pressed[got] : 0);
			got++;
			if (k == KEY_PLAY)
				guard_user_play();
			us += (uint64_t)(BUSY / 2 + rand() % (BUSY + 1)) * 1000; /* drawing */
		}
		if (!(speaker_pins >> 23 & 1) || rest >= 784)
			wrong = us;
		else if (us - wrong > 80000 + BUSY * 1000)
			return fail(seed, "the speaker is on with headphones plugged in", 0, 0);
		delay(1);
		us += (uint64_t)(rand() % 100);
	}
	return got == n ? 0 : fail(seed, "presses are missing", got, n);
}

int main(void)
{
	int bad = 0, first = getenv("SEED") ? atoi(getenv("SEED")) * 100 : 0;
	for (int seed = first; seed < first + 60; seed++) { /* each in a process of its own: with fresh variables */
		int st = 1;
		fflush(stdout);
		pid_t p = fork();
		if (!p) {
			srand((unsigned)seed);
			int r = run(seed);
			fflush(stdout);
			_exit(r);
		}
		waitpid(p, &st, 0);
		bad += st != 0;
	}
	printf(bad ? "wire_test: %d FAILED\n" : "wire_test: all passed\n", bad);
	return bad != 0;
}
