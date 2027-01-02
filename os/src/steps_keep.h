#ifndef STEPS_KEEP_H
#define STEPS_KEEP_H
/* Today in the file of the steps. Two need this: what saves the settings (keep.c), and the part of Steps for that file (steps_file.h). Neither of them is always
 * in memory, and each has it for itself. STEPS_KEEP: where */
#include "player.h"
#include "settings.h"
#include "steps.h"
#include "fs.h"

/* The file, ready to be read and written; 0 = there is no place for it. A new one is made for no longer than so many ms: -1 = there is more of that to do,
 * and battery_tick() asks for it. 0 ms: nothing is written yet, not even its name.
 * It is filled with zeros: otherwise it would hold what was there before, even the days of somebody else. That is 85 writes, for which some cards need
 * seconds. */
STEPS_KEEP static int steps_open(FIL *f, uint32_t ms)
{
	struct day d[512 / sizeof(struct day)] = { 0 }; /* a sector */
	UINT n;
	const char *path = own_file(STEPS_FILE);
	pace.making = path && !ms;
	if (!path || f_open(f, path, FA_READ | FA_WRITE | (ms ? FA_OPEN_APPEND : FA_OPEN_EXISTING)) != FR_OK)
		return -pace.making;
	uint32_t was = (uint32_t)f_size(f), t0 = clock_ms();
	while ((uint32_t)f_size(f) < 2 * STEPS_HALF) {
		if (pace.making || write_well(f, d, sizeof(d), &n) != FR_OK) { /* no more room */
			f_close(f);
			return -pace.making;
		}
		pace.making = clock_ms() - t0 >= ms;
	}
	pace.making = 0;
	return was >= 2 * STEPS_HALF || f_sync(f) == FR_OK; /* from now on it stays as long as it is */
}

/* wherever the settings are saved: today goes into the file, if there is a place for one, and then a new day begins if it is time. ms: for steps_open() */
STEPS_KEEP static void steps_day(uint32_t ms)
{
	FIL f;
	struct day d, *now = &steps.today;
	UINT n;
	uint32_t date = 0;
	do {
		int open = pace.there && now->date && (date || pace.making || now->steps != pace.kept) ? steps_open(&f, ms) : (pace.making = 0);
		if (open < 0) /* the day waits, too */
			return;
		if (open) {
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

#endif
