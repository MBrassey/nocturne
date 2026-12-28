/* Crash recorder. A fault or an interrupt nobody handles would otherwise freeze the player with USB
 * dead. This notes what happened in crash[], then feeds the watchdog for a while so the host can
 * read it over USB; after that the watchdog restarts the player into its own system. */
#include "crash.h"
#include "hw.h"

#define NVEC    0x3a
#define VEC_USB 0x1c /* the loader's own interrupt */

volatile uint32_t *crash; /* exception, r0-r3, r12, lr, pc, psr, CFSR, HFSR, fault address, irq enables, sp */

static void crash_loop(void)
{
	uint32_t start = cycles(), secs = 0;
	__asm__ volatile("cpsie i");
	while (secs < 25) {
		WD_CTL |= 1;
		if (cycles() - start > 96000000u) {
			start = cycles();
			secs++;
		}
	}
	for (;;)
		;
}

__attribute__((used)) static void crash_note(uint32_t *f)
{
	uint32_t ipsr;
	__asm__ volatile("mrs %0, ipsr" : "=r"(ipsr));
	ipsr &= 0x1ff;
	for (int i = 0; i < 8; i++)
		crash[1 + i] = f[i];
	crash[9] = REG(0xe000ed28);
	crash[10] = REG(0xe000ed2c);
	crash[11] = REG(0xe000ed38);
	crash[12] = REG(0xe000e100);
	crash[13] = (uint32_t)f;
	crash[0] = ipsr | 0x100;
	REG(0xe000ed28) = REG(0xe000ed28);
	if (ipsr >= 16)
		REG(0xe000e180 + (ipsr - 16) / 32 * 4) = 1u << ((ipsr - 16) & 31);
	f[6] = (uint32_t)crash_loop & ~1u;
	f[7] = 0x01000000;
}

__attribute__((naked)) static void crash_entry(void)
{
	__asm__ volatile("tst lr, #4\n ite eq\n mrseq r0, msp\n mrsne r0, psp\n b crash_note");
}

void crash_init(volatile uint32_t *where)
{
	static uint32_t own[64] __attribute__((aligned(256)));
	uint32_t *vec = (uint32_t *)REG(0xe000ed08);
	crash = where;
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
}
