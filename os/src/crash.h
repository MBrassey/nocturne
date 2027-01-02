#ifndef A02_CRASH_H
#define A02_CRASH_H
#include <stdint.h>

/* Health record, in memory that neither the boot ROM nor the original boot record writes: it survives
 * a restart. At startup the old one moves to LAST. A copy is saved with the settings, for when the power
 * was cut (shell/startup.c). tools/player.py report shows both. */
/* RAN: the end came without notice. CABLE_OUT, NO_COMPUTER: how USB recovery ended (recovery.c). REPAIRED: for the sake of
 * the built-in storage (nand.h). RUNG: it only looked switched off, on USB power, and the alarm came. NEW_VERSION: another one is next (updateapp.c) */
enum { RAN, OFF, ORIGINAL, RECOVERY, HELD_BACK, FAULT, UPDATED, CABLE_OUT, NO_COMPUTER, REPAIRED, RUNG, NEW_VERSION };
#define GAP_BY 6        /* fault[6]: the code address of the watchdog feed that ended the longest time without one */
#define IN_THE_DARK 256 /* fault[1], beside that number: nobody was looking, and the next start is to be as dark and quiet */
enum { PH_START, PH_UI, PH_READ, PH_DECODE, PH_QUEUE, PH_DRAW, PH_KEYS, PH_CARD };
struct record {
	uint32_t magic, how;
	uint8_t phase, speed; /* PH_*, and the processor's, in 48 MHz */
	uint16_t again;       /* pages of the built-in storage that needed the slower clock (nand.c): how many; from 0x8000 on it went on with that */
	uint32_t fed_by;      /* code address of the last watchdog feed */
	uint32_t up_ms;
	uint32_t gap;         /* longest time between feeds, in cycles(); which feed ended it: fault[GAP_BY] */
	uint32_t ladder_min, battery_min; /* ladder: lowest reading with no button down */
	/* Button readings too short for a finger, their lowest value, and the battery at that moment. */
	uint32_t dips, dip_low, dip_battery;
	uint32_t stack_free, underruns, stalls, card_errors, soak;
	uint32_t battery; /* at the last second counted */
	uint32_t from_card; /* in LAST: power was lost; this is the copy last saved with the settings */
	uint32_t fault[12]; /* exception, r0-r3, r12, lr, pc, psr, CFSR, HFSR, fault address. REPAIRED: what has refused something (nand.c), and
	                     * how many such starts there were before, one after the other: from the start on (shell/startup.c). Always: the place for which the built-in storage has closed
	                     * the last time, and the reason (stop() in nand.c); and the first sector of a page that is as it was before it was saved for the last time, and how many
	                     * of those there were (gone_with() in nand.c); and GAP_BY */
	uint32_t woken; /* what switched the player on (power.c), above it what had been allowed to; 0: a restart */
	uint32_t by_hand; /* since when (ms) the processor sends the pictures, as the display's DMA did not end (lcd.c); 0: it does */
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
#define PHASE(p) (REC->phase = (uint8_t)(p))

void crash_init(volatile uint32_t *where); /* 14 words: how the previous run crashed, if it did */
void record_sample(uint32_t now, uint32_t ladder, uint32_t battery);
#endif
