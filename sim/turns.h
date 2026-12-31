/* A clock for tests that runs as fast as the player works, whatever computer they are on. The compiler calls
 * __sanitizer_cov_trace_pc() between any two jumps (-fsanitize-coverage=trace-pc in the Makefile), so every turn of every loop
 * counts. The player does about eight of them in a microsecond (compared with the instructions that os/host/photo_speed.c counts,
 * for photos of all kinds). To that comes waiting, as for the card: turns_read().
 * After 5 s without wdt_feed() the player would start anew: that ends the test and shows where the program was. (TURNS=MS shows
 * it after so long already, and goes on.) */
#ifndef A02_TURNS_H
#define A02_TURNS_H
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#define TURNS_PER_MS 8000ul
static unsigned long turns_all, turns_fed; /* all of them; those when the watchdog was fed last */
static unsigned long turns_unfed;          /* the longest time without that */
static unsigned long turns_look = 5000 * TURNS_PER_MS, turns_most;
static uint64_t waited_us;
void __sanitizer_print_stack_trace(void);
static __attribute__((noinline, no_sanitize_coverage)) void turns_long(void)
{
	int ends = turns_most == 5000 * TURNS_PER_MS || !turns_most;
	printf(ends ? "FAILED: the watchdog starts the player anew\n" : "here:\n");
	fflush(stdout);
	__sanitizer_print_stack_trace();
	if (ends) abort();
}
__attribute__((no_sanitize_coverage, no_sanitize("address", "undefined"))) void __sanitizer_cov_trace_pc(void)
{
	if (++turns_all == turns_look) turns_long();
}
/* to be called by wdt_feed() */
static inline void turns_feed(void)
{
	if (!turns_most) turns_most = (getenv("TURNS") ? (unsigned long)atol(getenv("TURNS")) : 5000) * TURNS_PER_MS;
	if (turns_all - turns_fed > turns_unfed) turns_unfed = turns_all - turns_fed;
	turns_fed = turns_all;
	turns_look = turns_fed + turns_most;
}
/* What f_read() takes at this place of the file, in microseconds, as FatFs and diskio.c do it: one millisecond for a command to the
 * card and something for each sector. Whole sectors come with one command; one that is not wanted as a whole comes with the seven
 * after it, and stays in memory. Waiting for the card feeds the watchdog. */
static inline void turns_read(uint64_t at, unsigned n)
{
	static uint64_t ahead, one = ~0ull; /* the sectors in memory: these eight, and the file's own */
	static int there;
	unsigned us = 0;
	turns_all += 150;
	while (n) {
		uint64_t s = at / 512;
		unsigned off = at % 512, k = !off ? n / 512 : 0, part = k ? k * 512 : n < 512 - off ? n : 512 - off;
		if (k > 1)
			us += 1000 + 60 * k;
		else if ((k || s != one) && (!there || s < ahead || s >= ahead + 8))
			us += 1000 + 60 * 8, ahead = s, there = 1;
		if (!k) one = s;
		at += part;
		n -= part;
	}
	waited_us += us;
	if (us) turns_feed();
}
static uint64_t time_us(void) { return turns_all / (TURNS_PER_MS / 1000) + waited_us; }
#endif
