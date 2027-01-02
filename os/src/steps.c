/* See steps.h. */
#include <stddef.h>
#include <string.h>
#include "steps.h"
#include "alarm.h"
#include "gfx.h"
#include "library.h"
#include "player.h"
#include "settings.h"
#include "tapes.h"
#include "tilt.h"
#include "wires.h"
#include "hw.h"
#include "fs.h"

#ifdef SIM
struct steps steps;
#endif

struct pace pace EXTRA;

/* ---------- counting ---------- */

/* How strong the movement is, whatever way up the player lies, without gravity and without what is too fast for legs: one value
 * every 40 ms. Now and then the last 2.6 seconds are compared with what was 0.2 to 1.8 seconds before them. What repeats itself
 * is walking, if it is strong enough: a weak movement has to be the more regular. */
#define GRID   40       /* ms */
#define EVERY  16       /* values */
#define PIECE  64       /* values that are compared.. */
#define FIRST  6        /* ..with those so many before them.. */
#define FAR    44       /* ..to so many */
#define LIKE   870      /* of 1024: how alike it has to be, together with its strength, for steps to begin.. */
#define STILL  290      /* ..and so much less to go on */
#define ENOUGH 200      /* 1024 = 1 g: more strength does not help */
#define MS(x)  ((x) * PERIOD / GRID)
#define LONG   MS(620)  /* from here on it may be two steps, one leg's, or an arm's.. */
#define HIGHER 13900000 /* ..and is, if it would lift anybody by more than 7 cm: strength times period squared */
#define LEAST  MS(270)
#define EARLY  18       /* the first steps count once the rhythm is there, but not those of long ago */
#define MOVES  236      /* the last 16 values together: less is standing still.. */
#define PART   5        /* ..and so is a 32nd of the whole */
_Static_assert(sizeof(pace.v) == PIECE + FAR + 2 && EVERY * GRID == STEPS_TIME, "values");
#define NEWEST (pace.v + sizeof(pace.v)) /* behind it */

/* how much two pieces of n values are alike, that end so many values ago */
static __attribute__((noinline)) int product(int a, int b, int n)
{
	const int8_t *x = NEWEST - a, *y = NEWEST - b;
	int sum = 0;
	do
		sum += *--x * *--y;
	while (--n);
	return sum;
}

static __attribute__((noinline)) void judge(void)
{
	int own = product(0, 0, PIECE), strength = (int)g_root((float)own), best = 0, like = 0, longer = 0, step = 0;
	for (int lag = FAR + 1; lag >= FIRST - 1; lag--) {
		int before = longer;
		longer = like;
		like = product(0, lag, PIECE) * 2048 / (own + product(lag, lag, PIECE) + 1);
		/* Was the last one a peak? A shorter one is the right one if it is nearly as good as the best: two steps are alike, too. */
		if (longer >= like && longer >= before && longer > best - (best >> 2)) {
			if (longer > best)
				best = longer;
			step = (lag + 1) * PERIOD + PERIOD / 2 * (like - before) / (like - 2 * longer + before - 1);
		}
	}
	if (step > LONG && strength * step * step > HIGHER)
		step >>= 1;
	if (step > LEAST && best + 2 * (strength < ENOUGH ? strength : ENOUGH) + WALKING * STILL >= LIKE) {
		pace.period = (uint16_t)step;
		pace.sure = pace.sure < 2 ? pace.sure + 1 : 7; /* three times in a row, and it is walking.. */
	} else {
		pace.sure = pace.sure > 3 ? pace.sure - 1 : 0; /* ..until it was not for five times */
	}
	int now = product(0, 0, 16);
	if (now <= MOVES || now <= own >> PART)
		pace.wait = 0;
	else if (pace.wait < EARLY)
		pace.wait++;
	if (WALKING) {
		uint32_t n = pace.wait * (256u * EVERY * PERIOD) / pace.period;
		steps.today.steps += n;
		steps.today.walk_steps += n;
		steps.today.time += pace.wait;
		steps.today.walk_time += pace.wait;
		pace.wait = 0;
		if (steps.today.steps - steps.wish.goal < n) { /* just now */
			player_bell = set.chime_off ? 0 : BELL;
			strcpy(tape_news, "Goal reached");
		}
		steps.today.sum = steps_sum(&steps.today);
	}
}

/* How the player is held, for pages that turn with it: as in turned.h + 1. 0 = it is on its head, or that is not clear: it points more than 32 degrees
 * to the side, or 27 if it is raised by 45 from lying flat, or 19 if by 30; and below 18 nothing is clear */
static void note_how(void)
{
	enum { CLEAR = 1280 };
	int right = tilt(pace.raw, 0), down = tilt(pace.raw, 1), a = down - right, b = down + right; /* both above 0: upright; one of them: on that side */
	pace.lies <<= 2;
	if ((uint32_t)(a + CLEAR) > 2 * CLEAR && (uint32_t)(b + CLEAR) > 2 * CLEAR)
		pace.lies |= (uint32_t)(3 + (b >> 31) * 2 + (a >> 31)); /* >> 31: -1 if it is below 0 */
}

void steps_poll(void)
{
	uint32_t t = clock_ms(), square = 0;
	if ((int32_t)(t - pace.due) < 0)
		return;
	pace.due = t + GRID; /* also while it sleeps: after 25 days this would seem to lie ahead */
	if (!(pace.there & AWAKE)) /* LENT, too */
		return;
	pace.raw[3] = 2; /* where they begin */
	wires(SENSOR, (uint8_t *)&pace.raw[3], 1, (uint8_t *)pace.raw, 6); /* no answer: as if nothing moved */
	note_how();
	if (pace.there == LENT) /* that is all that was wanted */
		return;
	for (int i = 0; i < 3; i++)
		square += (uint32_t)(pace.raw[i] * pace.raw[i]);
	int m = (int)g_root((float)square);
	if (m > 8000) /* nearly 2 g */
		m = 8000;
	do {
		pace.slow += m - (pace.slow >> 4);
		pace.a += (m - (pace.slow >> 4) - pace.a) >> 1;
		pace.b += (pace.a - pace.b) >> 1;
		memmove(pace.v, pace.v + 1, sizeof(pace.v) - 1);
		NEWEST[-1] = (int8_t)(pace.b >> 5);
		if (++pace.turn % EVERY == 0)
			judge();
		pace.next += GRID;
	} while ((int32_t)(t - pace.next) >= 0);
	pace.due = pace.next + (cycles() >> 4 & 31); /* irregular on purpose: a machine that turns 24 times a second would seem to go slowly otherwise */
}

/* ---------- the day ---------- */

uint32_t steps_late(void)
{
	uint32_t date = REG(CLOCK_DATE);
	return pace.there == AWAKE && clock_now() >= 0 && date != steps.today.date ? date : 0;
}
