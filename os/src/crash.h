#ifndef A02_CRASH_H
#define A02_CRASH_H
#include <stdint.h>

/* Health record, in memory that neither the boot ROM nor the original boot record writes: it survives
 * a restart (not a power cut). At startup the old one moves to LAST. tools/player.py report shows both. */
enum { RAN, OFF, ORIGINAL, RECOVERY, HELD_BACK, FAULT }; /* RAN: the end came without notice */
enum { PH_START, PH_UI, PH_READ, PH_DECODE, PH_QUEUE, PH_DRAW, PH_KEYS, PH_CARD };
struct record {
	uint32_t magic, how, phase;
	uint32_t fed_by;      /* code address of the last watchdog feed */
	uint32_t up_ms;
	uint32_t gap;         /* longest time between feeds, in cycles (cannot see beyond 174 ms) */
	uint32_t ladder_min, battery_min; /* ladder: lowest reading with no button down */
	/* Button readings too short for a finger, their lowest value, and the battery at that moment. */
	uint32_t dips, dip_low, dip_battery;
	uint32_t stack_free, underruns, stalls, card_errors, soak;
	uint32_t spare[2];
	uint32_t fault[12]; /* exception, r0-r3, r12, lr, pc, psr, CFSR, HFSR, fault address */
};
_Static_assert(sizeof(struct record) <= 0x80, "record size");

#ifdef SIM
extern struct record sim_record;
#define REC (&sim_record)
#else
#define REC  ((volatile struct record *)0x137e00)
#define LAST ((volatile struct record *)0x137e80)
#endif
#define PHASE(p) (REC->phase = (p))

void crash_init(volatile uint32_t *where); /* 14 words: how the previous run crashed, if it did */
void record_sample(uint32_t now, uint32_t ladder, uint32_t battery);
#endif
