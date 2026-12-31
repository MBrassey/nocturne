/* Starts a second boot record that a computer has put into memory, as if the player had just been switched on. For trials of the safety
 * net (net.c) on a real player before it is written to one: tools/try_net.py. Whatever happens in such a trial, nothing in the built-in
 * storage has changed, and with the next restart the player is as it was.
 *
 * The first record starts the second one with r0 = where it begins, r1 = USB recovery, r2 = 3, its stack below 0x1017e0 and interrupts
 * allowed. What is switched on then, and how fast the processor runs, is in the list that comes with the job. */
#include <stdint.h>

#define REG(a)   (*(volatile uint32_t *)(a))
#define POWER    REG(0xc0010028) /* bit 30: there is power from a cable */
#define PMU_KEY  REG(0xc001002c) /* bit 1: Play is down */
#define VOLTS    (REG(0xc0010040) & 0x3ff) /* the other sign of a cable: more than 512 */
#define WD_CTL   REG(0xc003001c)
#define ICSR     REG(0xe000ed04)
#define VTOR     REG(0xe000ed08)
#define SYST_CSR REG(0xe000e010)
#define WISH     REG(0x130000)   /* asks for USB recovery after a restart.. */
#define ASKS     0xadf0adf0      /* ..with this */
#define HOW_FAR  REG(0x137db8)   /* outlives a restart: so many registers are set, or one more if the start has begun. The net writes.. */
#define FAR      0xc01d0000      /* ..there as well when it ends a start (net.c), but never something like this */
#define ENTRY    0x10eb01u
#define RECOVERY 0x114du         /* in the boot ROM */

typedef void (*reader)(uint8_t *to, uint32_t sector, uint32_t count);
enum { AT_ONCE, CABLE_OUT, PLAY_DOWN };
extern struct {
	uint32_t to, from, bytes;    /* the end of the boot record */
	uint32_t wait;               /* for what, before it begins */
	const uint32_t *picture;     /* for shown() */
	reader *read_at;             /* where the net keeps the function that reads the boot area */
	void (*show)(void (*recovery)(void), reader read, void *message); /* the boot program's own */
	uint32_t turns;              /* how long stands() stands still, if nobody ends that */
	volatile uint32_t ended;     /* set if so */
	volatile uint32_t signs;     /* of a cable, when the start begins: the first one << 16, and the voltage */
	uint32_t steps;
	struct { uint32_t at, keep, set; } step[]; /* registers, in this order */
} job;

static void copy(volatile uint32_t *to, const volatile uint32_t *from, uint32_t bytes)
{
	for (uint32_t i = 0; i < bytes / 4; i++)
		to[i] = from[i];
}

static void quiet(void)
{
	__asm__ volatile("cpsid i");
	SYST_CSR = 0;
	for (uint32_t i = 0; i < 2; i++) {
		REG(0xe000e180 + 4 * i) = ~0u;
		REG(0xe000e280 + 4 * i) = ~0u;
	}
	ICSR = 5u << 25;
	VTOR = 0;
	__asm__ volatile("dsb\n isb");
}

/* To `pc` with this stack, out of an interrupt as well */
static void __attribute__((noreturn)) enter(uint32_t pc, uint32_t sp)
{
	uint32_t *f = (uint32_t *)sp - 8, inside;
	const uint32_t frame[8] = { pc, RECOVERY, 3, 0, 0, 0, pc & ~1u, 1u << 24 };
	for (int i = 0; i < 8; i++)
		f[i] = frame[i];
	__asm__ volatile("mrs %0, ipsr" : "=r"(inside));
	if (inside)
		__asm__ volatile("dsb\n msr msp, %0\n cpsie i\n bx %1" : : "r"(f), "r"(0xfffffff9u) : "memory");
	register uint32_t r3 __asm__("r3") = (uint32_t)f;
	__asm__ volatile("movs r0, #0\n msr basepri, r0\n mov sp, %0\n msr control, r0\n isb\n cpsie i\n pop {r0-r2}\n add sp, #20\n bx r0"
		: : "r"(r3) : "r0", "r1", "r2", "memory");
	__builtin_unreachable();
}

/* If the player stands still from here on, only its watchdog ends that. Then this tells where it was. */
static void far(uint32_t n)
{
	HOW_FAR = FAR + n;
	__asm__ volatile("dsb");
}

/* Waits for somebody to do what the job says, but not for ever: a turn takes some twenty times as long as in stands() */
static void wait(void)
{
	uint32_t was_in = 0;
	for (uint32_t sure = 0, i = 0; job.wait != AT_ONCE && sure < 100000 && i < job.turns / 16; i++) {
		WD_CTL |= 1;
		was_in |= VOLTS > 512;
		uint32_t out = !(POWER & 1u << 30) || (was_in && VOLTS <= 512);
		sure = (job.wait == CABLE_OUT ? out : (PMU_KEY & 2) != 0) ? sure + 1 : 0;
	}
	job.signs = (POWER >> 30 & 1) << 16 | VOLTS;
}

__attribute__((used, noreturn)) static void run(void)
{
	quiet();
	WISH = ASKS; /* until the start begins, every restart is to lead to USB recovery */
	for (uint32_t i = 0; i < job.steps; i++) {
		far(i);
		REG(job.step[i].at) = (REG(job.step[i].at) & job.step[i].keep) | job.step[i].set;
	}
	far(job.steps);
	wait();
	copy((uint32_t *)job.to, (const uint32_t *)job.from, job.bytes);
	far(job.steps + 1);
	WISH = 0;
	enter(ENTRY, 0x1017e0);
}

__attribute__((naked, used)) void cold(void)
{
	__asm__("cpsid i\n ldr r0, =0x137c00\n mov sp, r0\n b run\n .ltorg");
}

static void from_memory(uint8_t *to, uint32_t sector, uint32_t count)
{
	copy((uint32_t *)to, job.picture + sector * 128, count * 512);
}

/* In the place of the boot program's own program for the picture: the net then reads the new one from memory. With the cable out this
 * start ends in a restart, which is to lead to USB recovery at once: the storage has a boot program without a net. But the boot program's
 * own one must not find that word: it would go there itself. */
__attribute__((used)) static void shown(void (*recovery)(void), reader read, void *message)
{
	*job.read_at = from_memory;
	WISH = 0;
	job.show(recovery, read, message);
	if (job.wait == CABLE_OUT)
		WISH = ASKS;
}

/* In the same place: a boot program that stands still. The restart is to lead to USB recovery. If neither the net nor the watchdog comes,
 * it restarts the player itself after some minutes, and says so. */
__attribute__((used)) static void stands(void)
{
	WISH = ASKS;
	for (uint32_t i = job.turns; i; i--)
		__asm__ volatile("");
	job.ended = 1;
	__asm__ volatile("dsb");
	WD_CTL = 0x5f; /* now */
	for (;;)
		;
}

/* The same with a dead timer: only the watchdog is to end that */
__attribute__((used)) static void dead(void)
{
	SYST_CSR = 0;
	stands();
}

/* In the place of the boot loader: USB recovery, while the picture stays on the display (as recovery.c does it) */
__attribute__((used)) static void reached(void)
{
	quiet();
	REG(0x100ae8) = 0;
	REG(0x100adc) = 0;
	enter(RECOVERY, 0x107f00);
}

__attribute__((section(".head"), used)) static void (*const head[])(void) = { cold, (void (*)(void))shown, stands, reached, dead };
