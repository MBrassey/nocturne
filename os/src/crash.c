/* Health record and crash handling. A fault or an interrupt nobody handles is written to the record,
 * the speaker goes off and the player restarts at once. A hang leaves the record as it was, and the
 * watchdog restarts the player. */
#include "crash.h"
#include "hw.h"
#include "power.h"

#define NVEC    0x3a
#define VEC_USB 0x1c /* the loader's own interrupt */
#define DIP     (15 * CYCLES_PER_MS)
#define STACK_MARK 0x57ac57acu

extern uint32_t __stack_bottom[], __stack_top[];

__attribute__((used, noreturn)) static void crash_note(uint32_t *f)
{
	uint32_t ipsr;
	__asm__ volatile("mrs %0, ipsr" : "=r"(ipsr));
	REC->fault[0] = (ipsr & 0x1ff) | 0x100;
	REC->fault[9] = REG(0xe000ed28);
	REC->fault[10] = REG(0xe000ed2c);
	REC->fault[11] = REG(0xe000ed38);
	REC->how = FAULT;
	if ((uint32_t)f >= 0x100000 && (uint32_t)f <= 0x138000 - 32 && !((uint32_t)f & 3))
		for (int i = 0; i < 8; i++)
			REC->fault[1 + i] = f[i];
	power_restart();
}

__attribute__((naked)) static void crash_entry(void)
{
	__asm__ volatile("tst lr, #4\n ite eq\n mrseq r0, msp\n mrsne r0, psp\n b crash_note");
}

/* Called with every watchdog feed. */
void record_sample(uint32_t now, uint32_t ladder, uint32_t battery)
{
	static uint32_t last, rest, dip_t, low, low_battery, scan;
	static int begun, down;
	uint32_t gap = begun ? now - last : 0;
	begun = 1;
	last = now;
	if (gap > REC->gap) {
		REC->gap = gap;
		REC->fault[GAP_BY] = REC->fed_by;
	}
	rest += gap;
	REC->up_ms += rest / CYCLES_PER_MS;
	rest %= CYCLES_PER_MS;
	if (battery < REC->battery_min)
		REC->battery_min = battery;
	if (ladder >= 640) { /* no button (headphones read lower than an empty jack) */
		if (ladder < REC->ladder_min)
			REC->ladder_min = ladder;
		if (down && now - dip_t < DIP) {
			REC->dips++;
			if (low < REC->dip_low) {
				REC->dip_low = low;
				REC->dip_battery = low_battery;
			}
		}
		down = 0;
	} else if (!down || ladder < low) {
		if (!down)
			dip_t = now;
		down = 1;
		low = ladder;
		low_battery = battery;
	}
	if (REC->up_ms - scan >= 1000) {
		uint32_t *p = __stack_bottom;
		scan = REC->up_ms;
		REC->battery = battery;
		while (p < __stack_top && *p == STACK_MARK)
			p++;
		REC->stack_free = (uint32_t)(p - __stack_bottom) * 4;
	}
}

static void record_begin(volatile uint32_t *where)
{
	volatile uint32_t *r = (volatile uint32_t *)REC, *l = (volatile uint32_t *)LAST;
	int known = REC->magic == REC_MAGIC; /* or the memory was without power, and may still hold parts of older ones */
	for (unsigned i = 0; i < sizeof(struct record) / 4; i++) {
		l[i] = known ? r[i] : 0;
		r[i] = 0;
	}
	if (known && (LAST->how == FAULT || LAST->how == RAN)) {
		for (int i = 0; i < 12; i++)
			where[i] = LAST->fault[i];
		if (LAST->how == RAN) { /* no fault: the last sign of life instead */
			where[0] = 0x200;
			where[7] = LAST->fed_by;
		}
	}
	REC->ladder_min = REC->battery_min = REC->dip_low = 0x3ff;
	REC->magic = REC_MAGIC;
}

AT_START void crash_init(volatile uint32_t *where)
{
	static uint32_t own[64] __attribute__((aligned(256), section(".bss.table"))); /* link.ld knows what fits before it */
	uint32_t *vec = (uint32_t *)REG(0xe000ed08);
	if ((uint32_t)vec < 0x100000) { /* started straight from the boot ROM: its table is read-only */
		for (int i = 0; i < 64; i++)
			own[i] = vec[i];
		vec = own;
		REG(0xe000ed08) = (uint32_t)own;
	}
	for (int i = 2; i < NVEC; i++)
		if (i != VEC_USB)
			vec[i] = (uint32_t)crash_entry | 1;
	__asm__ volatile("dsb\n isb");
	record_begin(where);
}
