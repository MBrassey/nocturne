#ifndef A02_ARM_H
#define A02_ARM_H
/* For tests on an emulated Cortex-M4 (qemu-system-arm, mps2-an386), which has memory where the player has its own.
 * The player's registers do not exist there. Touching one is a fault, which is answered from plain memory: FAKE(). */
#include <stdint.h>

#ifndef REG
#define REG(a) (*(volatile uint32_t *)(a))
#endif
#define FAKE(a) (*(volatile uint32_t *)((a) - 0xc0000000u + 0x20000000u))

void main(void), start(void);
static uint32_t failed;

static uint32_t host(uint32_t op, const void *arg)
{
	register uint32_t r0 __asm__("r0") = op;
	register const void *r1 __asm__("r1") = arg;
	__asm__ volatile("bkpt 0xab" : "+r"(r0) : "r"(r1) : "memory");
	return r0;
}
static void say(const char *s) { host(4, s); }
static void check(int ok, const char *what)
{
	say(ok ? "ok    " : "FAIL  ");
	say(what);
	say("\n");
	failed += !ok;
}

/* A load or store of one of the player's registers: done on the copy, and on it goes. */
__attribute__((used)) void fault(uint32_t *low, uint32_t *high)
{
	uint32_t at = REG(0xe000ed38), pc = low[6];
	uint32_t i = *(uint16_t *)pc, w = *(uint16_t *)(pc + 2), rt, load;
	if ((REG(0xe000ed28) & 0x8200) != 0x8200 || at < 0xc0000000u || at >= 0xc0200000u) {
		say("FAIL  a fault of its own\n");
		host(0x18, (void *)0x20023);
	}
	if ((i & 0xf000) == 0x6000) {
		rt = i & 7;
		load = i >> 11 & 1;
		low[6] += 2;
	} else if ((i & 0xf600) == 0x5000) {
		rt = i & 7;
		load = i >> 11 & 1;
		low[6] += 2;
	} else if ((i & 0xffc0) == 0xf840 || (i & 0xffc0) == 0xf8c0) {
		rt = w >> 12;
		load = i >> 4 & 1;
		low[6] += 4;
		if ((i & 0xffc0) == 0xf840 && (w & 0x900) == 0x900) { /* the address moves on */
			uint32_t *n = (i & 15) < 4 ? &low[i & 15] : &high[(i & 15) - 4];
			*n += w & 0x200 ? w & 255 : -(w & 255);
		}
	} else {
		say("FAIL  an instruction the test does not know\n");
		host(0x18, (void *)0x20023);
		return;
	}
	uint32_t *r = rt < 4 ? &low[rt] : rt == 12 ? &low[4] : rt == 14 ? &low[5] : &high[rt - 4];
	if (load)
		*r = FAKE(at);
	else
		FAKE(at) = *r;
	REG(0xe000ed28) = 0xffffffff;
	REG(0xe000ed2c) = 0xffffffff;
}
__attribute__((naked)) static void hard_fault(void)
{
	__asm__ volatile("mrs r0, msp\n push {r4-r11, lr}\n mov r1, sp\n sub sp, #4\n bl fault\n add sp, #4\n pop {r4-r11, pc}");
}
static void end(const char *name)
{
	say(name);
	say(failed ? ": FAILED\n" : ": all passed\n");
	host(0x18, (void *)(failed ? 0x20023 : 0x20026));
}

__attribute__((naked, used)) void start(void) { __asm__ volatile("cpsid i\n b main"); }
#ifndef USB_INTERRUPT
#define USB_INTERRUPT 0
#endif
__attribute__((section(".vectors"), used)) static const uint32_t first[64] = {
	0x118000, (uint32_t)start, 0, (uint32_t)hard_fault, [28] = (uint32_t)USB_INTERRUPT };
#endif
