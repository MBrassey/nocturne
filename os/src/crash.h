#ifndef A02_CRASH_H
#define A02_CRASH_H
#include <stdint.h>

/* Health record, in memory that neither the boot ROM nor the original boot record writes: it survives
 * a restart. At startup the old one moves to LAST. A copy is saved with the settings, for when the power
 * was cut (main.c). tools/player.py report shows both. */
enum { RAN, OFF, ORIGINAL, RECOVERY, HELD_BACK, FAULT, UPDATED }; /* RAN: the end came without notice */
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
	uint32_t battery; /* at the last second counted */
	uint32_t from_card; /* in LAST: power was lost; this is the copy last saved with the settings */
	uint32_t fault[12]; /* exception, r0-r3, r12, lr, pc, psr, CFSR, HFSR, fault address */
};
_Static_assert(sizeof(struct record) <= 0x80, "record size");

#ifdef SIM
extern struct record sim_record, sim_last;
#define REC (&sim_record)
#define LAST (&sim_last)
#else
#define REC  ((volatile struct record *)0x137e00)
#define LAST ((volatile struct record *)0x137e80)
#endif
#define REC_MAGIC 0x4e4f4352u
#define PHASE(p) (REC->phase = (p))

void crash_init(volatile uint32_t *where); /* 14 words: how the previous run crashed, if it did */
void record_sample(uint32_t now, uint32_t ladder, uint32_t battery);
#endif
