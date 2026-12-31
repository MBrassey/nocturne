/* USB recovery without a restart: the boot ROM's own recovery routine is called directly, so the picture
 * stays on the screen. By itself that routine is a dead end: it waits for ever, even with no computer there.
 * So a timer looks after it. No computer finds the player: USB starts afresh, and after a few times the
 * player goes back to its own system. The cable is pulled out: back too. The computer starts a program that
 * it has sent: the timer goes, and the rest is as if the ROM had been started by itself. */
#include "recovery.h"
#include "crash.h"
#include "hw.h"
#include "power.h"
#include "ui.h"

#define ROM_ENTRY 0x114cu
#define ROM_START 0xffeef7ffu /* its first two words, to know this ROM */
#define ROM_NEXT  0xfcf4f003u
#define ROM_STACK 0x107f00u
#define COMMAND(o) REG(0x100ae8 + (o)) /* where the ROM puts a command: "USBC", and from byte 15 on what to do */
#define USBC      0x43425355u
#define PROGRAM   0x20cdu     /* start the program at.. */
#define CONFIGURED (REG(0x100adc) >> 8 & 0xff)
#define ADDRESS   (REG(0xc0140104) & 0x7f)

#define USB       (16 + 12)   /* its interrupt */
#define ICSR      REG(0xe000ed04)
#define VTOR      REG(0xe000ed08)
#define SYST_CSR  REG(0xe000e010)
#define SYST_RVR  REG(0xe000e014)
#define SYST_CVR  REG(0xe000e018)
#ifndef TICK
#define TICK      480000u /* 10 ms: the ROM's routine runs at 48 MHz */
#endif
#define PATIENCE  700     /* ticks for the computer to find the player */
#define OUT       100     /* ticks without the cable */
#define STARTS    3

static struct {
	uint32_t vec[64], waited, out, starts;
	void (*usb)(void); /* the ROM's own */
} g __attribute__((section(".xtra"), aligned(256)));

static void __attribute__((noreturn)) leave(uint32_t how)
{
	REC->how = how;
	power_restart();
}

/* As if unplugged for half a second, or the computer would not notice. Then out of the timer's interrupt into
 * the ROM's routine: an interrupt return to there. */
static void __attribute__((noreturn)) start_again(void)
{
	uint32_t *f = (uint32_t *)(ROM_STACK - 32);
	REG(0xc0000000) &= ~0x18000u; /* USB held in reset */
	for (int i = 0; i < 50; i++) {
		while (!(SYST_CSR & 1u << 16))
			;
		WD_CTL |= 1;
	}
	for (int i = 0; i < 6; i++)
		f[i] = 0;
	f[6] = ROM_ENTRY;
	f[7] = 1u << 24;
	__asm__ volatile("dsb\n msr msp, %0\n bx %1" : : "r"(f), "r"(0xfffffff9u) : "memory"); /* it reads f[] */
	__builtin_unreachable();
}

/* The ROM carries out a command inside its USB interrupt, and a program starts right after that. Such a program brings
 * an interrupt table of its own and knows nothing of a timer, so not even one that has just run out may be left. */
static void usb(void)
{
	g.usb();
	if (COMMAND(0) == USBC && (COMMAND(12) >> 24 | (COMMAND(16) & 0x7f) << 8) == PROGRAM) {
		SYST_CSR = 0;
		ICSR = 1u << 25;
		VTOR = 0;
		__asm__ volatile("dsb\n isb");
	}
}

static void tick(void)
{
	g.out = usb_powered() ? 0 : g.out + 1;
	if (g.out > OUT)
		leave(CABLE_OUT);
	g.waited = CONFIGURED == 1 || ADDRESS ? 0 : g.waited + 1;
	if (g.waited > PATIENCE) {
		g.waited = 0;
		if (++g.starts >= STARTS)
			leave(NO_COMPUTER);
		start_again();
	}
}

int recovery_known(void)
{
	return REG(ROM_ENTRY) == ROM_START && REG(ROM_ENTRY + 4) == ROM_NEXT;
}

void recovery_start(void)
{
	const volatile uint32_t *rom = (const volatile uint32_t *)0;
	__asm__ volatile("" : "+r"(rom)); /* its interrupt table lies at address 0 */
	__asm__ volatile("cpsid i");
	SYST_CSR = 0;
	for (int i = 0; i < 2; i++) { /* the ROM's routine switches on the only one it needs */
		REG(0xe000e180 + 4 * i) = ~0u;
		REG(0xe000e280 + 4 * i) = ~0u;
	}
	for (int i = 0; i < 64; i++)
		g.vec[i] = rom[i];
	g.usb = (void (*)(void))g.vec[USB];
	g.vec[USB] = (uint32_t)usb | 1;
	g.vec[15] = (uint32_t)tick | 1;
	g.waited = g.out = g.starts = 0;
	COMMAND(0) = 0;
	REG(0x100adc) = 0;
	VTOR = (uint32_t)g.vec;
	SYST_RVR = TICK;
	SYST_CVR = 0;
	SYST_CSR = 7;
	__asm__ volatile("dsb\n isb\n movs r2, #0\n msr basepri, r2\n mov sp, %0\n msr control, r2\n isb\n cpsie i\n bx %1"
		: : "r"(ROM_STACK), "r"(ROM_ENTRY | 1) : "r2", "memory");
	__builtin_unreachable();
}
