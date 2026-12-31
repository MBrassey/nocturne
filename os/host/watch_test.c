/* The installer's part (boot/panel.bin, as it goes onto the player) on an emulated Cortex-M4: a loader that makes its
 * calls from inside an interrupt, as the maker's does, and programs that end, do not end, or crash. */
#include "arm.h"
#include "watch.h"

#define PANEL ((uint32_t *)0x134000)
#define JOB ((volatile uint32_t *)0x134c00)
#define MARK REG(0x130000)
#define VECTORS ((uint32_t *)0x119400)
#define USB 12 /* the interrupt */

struct answer { const void *at; uint32_t size; };
static volatile uint32_t turns;       /* of the main loop */
static const struct answer *volatile got;
static volatile uint32_t calls, broken; /* registers the call did not preserve */

__asm__(".section .panel,\"a\"\n.incbin \"boot/panel.bin\"\n.previous\n");
/* The player's registers are plain memory here, somewhere else: so the program's addresses of them are changed. */
static void move_registers(void)
{
	for (uint32_t *p = PANEL; p < PANEL + 0xc00 / 4; p++)
		if (*p >= 0xc0000000u && *p < 0xc0200000u)
			*p = (uint32_t)&FAKE(*p);
}

static void dead(void) { for (;;) ; } /* what the loader puts in every other place of its table */

/* the loader's answer to "call": r4-r11 must be as before */
__attribute__((naked)) static const void *call(uint32_t f)
{
	(void)f;
	__asm__ volatile(
		"push {r4-r11, lr}\n sub sp, #4\n"
		"mov r4, #0x44\n mov r5, #0x55\n mov r6, #0x66\n mov r7, #0x77\n mov r8, #0x88\n mov r9, #0x99\n mov r10, #0xaa\n mov r11, #0xbb\n"
		"blx r0\n"
		"cmp r4, #0x44\n it eq\n cmpeq r5, #0x55\n it eq\n cmpeq r6, #0x66\n it eq\n cmpeq r7, #0x77\n"
		"it eq\n cmpeq r8, #0x88\n it eq\n cmpeq r9, #0x99\n it eq\n cmpeq r10, #0xaa\n it eq\n cmpeq r11, #0xbb\n"
		"ittt ne\n ldrne r1, =broken\n movne r2, #1\n strne r2, [r1]\n"
		"add sp, #4\n pop {r4-r11, pc}\n .ltorg");
}
static void usb(void)
{
	got = call((uint32_t)PANEL | 1);
	calls++;
}
static const struct answer *ask(uint32_t what, uint32_t program, uint32_t hundredths)
{
	uint32_t n = calls, t = turns;
	JOB[0] = what;
	JOB[1] = program;
	JOB[2] = hundredths;
	REG(0xe000e200) = 1u << USB;
	__asm__ volatile("dsb\n isb");
	while (calls == n)
		;
	for (; turns < t + 1000; turns++)
		;
	return got;
}

/* ---- programs */
static const uint32_t data[3] = { 0x4e4f5449, 2, 3 };
static const struct answer fine = { data, 12 };
static const void *ends(void) { return &fine; }
static void slowly(int turns_of_it)
{
	for (volatile int i = 0; i < turns_of_it; i++)
		;
}
static const void *waits(void) /* for a chip that never answers, some calls deep */
{
	volatile uint32_t room[40];
	for (int i = 0; i < 40; i++)
		room[i] = 0xabcd0000u + (uint32_t)i;
	while (!(FAKE(0xc0150004) & 0x80000000u))
		room[0]++;
	return &fine;
}
__attribute__((naked, noinline)) static const void *spins(void) { __asm__ volatile("mov r4, #1\n mov r11, #2\n mov r3, #7\n0: b 0b"); }
__attribute__((naked, noinline)) static const void *deep(void)
{
	__asm__ volatile("push {r4-r11, lr}\n sub.w sp, sp, #4096\n movs r0, #0\n mov r1, sp\n0: str r0, [r1], #4\n adds r0, #1\n cmp r0, #1024\n bne 0b\n1: b 1b");
}
__attribute__((naked, noinline)) static const void *nonsense(void) { __asm__ volatile("push {r4-r11, lr}\n mov r5, #5\n udf #0"); }
static const void *astray(void) /* reads where nothing is */
{
	return (const void *)REG(0x50000000);
}
static const void *blocks(void) /* the timer has to wait, but not for ever */
{
	__asm__ volatile("cpsid i");
	slowly(9000000);
	__asm__ volatile("cpsie i");
	while (!FAKE(0xc0150010))
		;
	return &fine;
}
static const void *slow(void) /* longer than one turn of the timer, but it ends */
{
	slowly(3000000);
	return &fine;
}

static int hung(const struct answer *a, uint32_t from, uint32_t to)
{
	const struct report *r = a->at;
	int ok = r == &report && a->size == sizeof(*r) && *(const uint32_t *)r->what == 0x474e5548 && !r->what[6] && MARK == 0xadf0adf0u;
	MARK = 0;
	return ok && r->saved[6] >= (from & ~1u) && r->saved[6] < to;
}

void main(void)
{
	uint32_t *v = VECTORS;
	for (int i = 0; i < 58; i++)
		v[i] = (uint32_t)dead;
	v[16 + USB] = (uint32_t)usb;
	REG(0xe000ed08) = (uint32_t)v;
	REG(0xe000ed14) |= 0x200; /* the stack is kept in step, as on the player */
	REG(0xe000e100) = 1u << USB;
	FAKE(0xc0030000 + 0x1c) = 0;
	FAKE(0xc01c0204) = 0;
	move_registers();
	__asm__ volatile("cpsie i");

	ask(2, 0, 0);
	check((FAKE(0xc003001c) & 0x3f) == 0x1b, "the watchdog is on");
	check((FAKE(0xc01c0204) & 1u << 11) && (FAKE(0xc01c0004 + 43 * 4) & 0x5f) == 0x40, "the screen is not selected");
	check((REG(0xe000e40c) & 0xff) >= 0x80, "the loader's interrupt ranks behind the timer");

	const struct answer *a = ask(4, (uint32_t)ends, 100);
	check(a == &fine, "a program that ends: its own answer");
	check(!(REG(0xe000e010) & 1) && !(REG(0xe000ed04) & 1u << 26) && v[15] == (uint32_t)dead && v[3] == (uint32_t)dead, "and the timer is off");
	check(ask(4, (uint32_t)slow, 5000) == &fine, "a slow one");

	a = ask(4, (uint32_t)spins, 5);
	check(hung(a, (uint32_t)spins, (uint32_t)spins + 24), "a program that never ends: a report");
	check(report.ticks == 5 && report.fault[0] == 15 && !report.fault[1] && report.saved[3] == 7 && report.kept[0] == 1 && report.kept[7] == 2 && report.exc == 0xfffffff1, "with its registers");
	check(!(REG(0xe000e010) & 1) && v[15] == (uint32_t)dead, "and the timer is off again");
	check(ask(4, (uint32_t)ends, 100) == &fine, "the next call works");

	FAKE(0xc0150008) = 0x1234;
	FAKE(0xc0070404) = 1;
	a = ask(4, (uint32_t)waits, 5);
	check(hung(a, 0x110000, 0x118000), "waiting for a chip");
	int seen = 0;
	for (int i = 0; i < 128; i++)
		seen += report.stack[i] == 0xabcd0005u;
	check(seen == 1 && report.storage[2] == 0x1234 && report.dma[1] == 1, "with its stack and the chip's registers");
	a = ask(4, (uint32_t)deep, 5);
	check(hung(a, (uint32_t)deep, (uint32_t)deep + 64) && report.stack[3] == 3, "with 4 KB on the stack");
	check(hung(ask(4, (uint32_t)blocks, 2), (uint32_t)blocks, (uint32_t)blocks + 64), "one that blocks interrupts for a while");

	a = ask(4, (uint32_t)nonsense, 5000);
	check(hung(a, (uint32_t)nonsense + 8, (uint32_t)nonsense + 9) && report.fault[0] == 3 && report.fault[1] == 1u << 16 && report.kept[1] == 5, "a program that crashes: a report at once");
	a = ask(4, (uint32_t)astray, 5000);
	check(hung(a, (uint32_t)astray, (uint32_t)astray + 8) && report.fault[0] == 3 && report.fault[1] == 0x8200 && report.fault[3] == 0x50000000, "one that reads where nothing is");
	check(!REG(0xe000ed28) && !REG(0xe000ed2c) && v[3] == (uint32_t)dead, "and nothing of that stays behind");
	check(ask(4, (uint32_t)ends, 100) == &fine, "the next call works");
	int all = 1;
	for (int i = 0; i < 30; i++)
		all &= hung(ask(4, (uint32_t)(i % 3 == 0 ? nonsense : i & 1 ? spins : deep), 1 + (uint32_t)i % 3), 0x110000, 0x118000) && ask(4, (uint32_t)ends, 9) == &fine;
	check(all, "30 more, one after the other");
	check(!broken, "the loader's registers are as before every time");
	end("watch_test");
}
