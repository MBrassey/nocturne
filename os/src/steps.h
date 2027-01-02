/* The step counter: what of it is always there. It looks at the motion sensor 25 times a second, whatever the player is doing
 * (steps_poll() in wdt_feed()), counts, and keeps the day. All that is to be seen of it, and all that is seldom needed, is a program
 * of its own (stepsapp.c): that also wakes the sensor, once at every start.
 *
 * How it counts, and how well, is told in docs/dev/steps.md. */
#ifndef A02_STEPS_H
#define A02_STEPS_H
#include <stddef.h>
#include <stdint.h>
#include "ff.h"

/* Two records, in memory that outlives a restart like the health record (crash.h, link.ld): the day that is being counted, and what
 * the listener has chosen. In STEPS_FILE every day of a year has two places, far apart, which are written one after the other: a power
 * cut takes no more than what came since the last time, and a clock that is set to another day and back finds its steps again. */
struct day {
	uint32_t date;  /* as CLOCK_DATE (alarm.h); 0 = the clock is not set */
	uint32_t steps; /* in 256ths */
	uint32_t time;  /* how long they took, in pieces of STEPS_TIME ms */
	uint32_t walk_steps, walk_time; /* the same since the walk began: that may go on over midnight */
	uint32_t goal;  /* the one of that day, as .steps; 0 = a day of version 0.9.0, which did not write it down */
	uint32_t told;  /* two days as clock_days() counts them (stepsapp.c): when somebody last thought about the goal, and in the lower half when it
	                 * was celebrated */
	uint32_t sum;   /* steps_sum() */
};
struct wish {
	uint32_t news;          /* one more with each change */
	uint32_t goal;          /* as .steps */
	uint8_t height, weight; /* cm and kg */
	uint8_t bits, mark;     /* these and all below: stepsapp.c */
	uint32_t began, held;
	uint32_t held_steps, held_time;
	uint32_t sum;
};
extern struct steps { struct day today; struct wish wish; } steps;
_Static_assert(sizeof(struct day) == 32 && sizeof(struct wish) == 32, "16 of them fill a sector");
_Static_assert(offsetof(struct day, sum) == 28 && offsetof(struct wish, sum) == 28, "of all before it");
#define steps_sum(r) sum_until(r, 28) /* settings.h */
#define STEPS_TIME 640

#define STEPS_FILE "/A02OS.STP"
#define STEPS_AT(date) (((date) >> 3 & 0x1e0) + ((date) & 31)) /* a place for each day of a year, */
#define PLACES 512                                             /* and all of them once more behind them */
#define STEPS_HALF (PLACES * sizeof(struct day))
#define WISHES 31      /* the place of the other record, where no day is */

extern struct pace {
	int16_t raw[4];      /* what the sensor said last: three directions, 4096 = 1 g */
	uint8_t there;       /* 0 = there is no sensor, and nothing happens at all; AWAKE; ASLEEP: no counting is wanted; LENT: but to know how it is held */
	uint8_t sure;        /* WALKING.. */
	uint8_t turn, wait;  /* steps.c */
	uint32_t due, next;
	uint32_t lies;       /* how the player was held at the last sixteen looks, two bits for each: 0 = that was not clear, or as in turned.h + 1 */
	uint8_t held;        /* turned.c */
	uint8_t making;      /* 1 = the file is not complete yet */
	uint16_t period;     /* ..and so long it takes from one step to the next, PERIOD = 40 ms */
	int slow, a, b;
	uint32_t kept, kept_time; /* so much of today is in the file */
	int8_t v[110];
} pace;
enum { AWAKE = 1, ASLEEP, LENT };
#define WALKING (pace.sure > 2)
#define PERIOD 16

void steps_poll(void);
uint32_t steps_late(void);  /* it was midnight, or the clock has been set: the new date; otherwise 0 */
/* steps_open() and steps_day(), what writes today into the file: steps_keep.h */

/* The sensor, for wires(): a DA213 or one like it. Only registers that its data sheet describes are written. */
#define SENSOR 0x4e
void sensor_on(int on); /* it works, or sleeps. Nobody counts steps: then it is awake only for a page that has to know how the player is held (turned.h) */

#endif
