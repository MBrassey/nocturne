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
#include "wires.h"
#include "hw.h"
#include "fs.h"

#ifdef SIM
#define SELDOM
struct steps steps;
#else
#define SELDOM __attribute__((noinline, section(".more")))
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
		pace.period = step;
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
		uint32_t n = pace.wait * (256u * EVERY * PERIOD) / (uint32_t)pace.period;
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

void steps_poll(void)
{
	uint32_t t = clock_ms(), square = 0;
	if (pace.there != AWAKE || (int32_t)(t - pace.due) < 0)
		return;
	pace.raw[3] = 2; /* where they begin */
	wires(SENSOR, (uint8_t *)&pace.raw[3], 1, (uint8_t *)pace.raw, 6); /* no answer: as if nothing moved */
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

/* A new one is filled with zeros at once: otherwise it would hold what was there before, even the days of somebody else. */
SELDOM int steps_open(FIL *f)
{
	struct day d[512 / sizeof(struct day)] = { 0 }; /* a sector */
	UINT n;
	const char *path = own_file(STEPS_FILE);
	if (!path || f_open(f, path, FA_READ | FA_WRITE | FA_OPEN_APPEND) != FR_OK)
		return 0;
	uint32_t was = (uint32_t)f_size(f);
	while ((uint32_t)f_size(f) < 2 * STEPS_HALF) {
		if (write_well(f, d, sizeof(d), &n) != FR_OK) { /* no more room */
			f_close(f);
			return 0;
		}
	}
	return was >= 2 * STEPS_HALF || f_sync(f) == FR_OK; /* from now on it stays as long as it is */
}

SELDOM void steps_day(void)
{
	FIL f;
	struct day d, *now = &steps.today;
	UINT n;
	uint32_t date = 0;
	do {
		if (pace.there && now->date && (date || now->steps != pace.kept) && steps_open(&f)) {
			int bad = 0, i = 0;
			for (; i < 4 && !bad; i++) { /* first both places are read, then written */
				f_lseek(&f, (STEPS_AT(now->date) + (uint32_t)i % 2 * PLACES) * sizeof(d));
				if (i < 2) {
					bad = f_read(&f, &d, sizeof(d), &n);
					int more = (int)(d.steps - pace.kept);
					if (!bad && d.date == now->date && d.sum == steps_sum(&d) && more >= 0) {
						/* more than none if the clock is back on a day that had begun, or this is another card */
						now->steps += (uint32_t)more;
						now->time += d.time - pace.kept_time;
						pace.kept = d.steps;
						pace.kept_time = d.time;
					}
				} else {
					now->sum = steps_sum(now);
					bad = f_write(&f, now, sizeof(d), &n);
				}
				player_fill();
			}
			bad |= f_done(&f, f_size(&f));
			if (i > 2) { /* else something may be there that is not known yet */
				/* If that went wrong it may be there all the same: it is written once more, but not counted twice */
				pace.kept = now->steps - (uint32_t)bad;
				pace.kept_time = now->time;
			}
		}
		date = steps_late();
		if (date) {
			if (now->date) /* what came before the clock was set is today's */
				now->steps = now->time = 0;
			pace.kept = pace.kept_time = 0;
			now->date = date;
			now->sum = steps_sum(now);
		}
	} while (date);
}
